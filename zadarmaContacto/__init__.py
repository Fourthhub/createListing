"""Guarda en el CRM de Zadarma el telefono de las reservas nuevas.

Sirve para que, cuando el huesped llame, en la pantalla salga su nombre y el
apartamento en el que esta, en vez de un numero desconocido.

Se ejecuta cada hora en vez de escuchar un webhook. Sale mas barato y mas
simple: no hay que dar de alta nada en Hostaway, no hay dos ejecuciones a la vez
compitiendo por crear el mismo cliente, y si una hora falla la siguiente vuelve
a mirar la misma ventana y recupera lo perdido.

Solo mira reservas RECIEN CREADAS. Hostaway toca cada reserva muchas veces a lo
largo de su vida, y preguntar a Zadarma en cada una de esas modificaciones es
trabajo tirado: el cliente ya esta desde la primera vez.
"""

import datetime
import logging
import os
import re

import azure.functions as func
import requests

from . import zadarma

URL_HOSTAWAY = "https://api.hostaway.com/v1"
TIMEOUT = 30

# Cuantas reservas se piden. Hostaway las devuelve ordenadas por ultima
# actividad, de mas reciente a mas antigua, y eso es estrictamente exacto
# (comprobado sobre 500). Una reserva recien creada esta siempre arriba, porque
# su ultima actividad es su propia creacion. 500 cubren mas de una semana de
# movimiento, asi que no hay que paginar ni aunque la funcion pase dias caida.
RESERVAS_POR_LECTURA = 500

# Ventana solapada a proposito. El temporizador va cada hora, pero se miran las
# ultimas 6, asi que un par de ejecuciones perdidas no cuestan ningun telefono.
# Lo repetido no hace nada: antes de crear se comprueba si el cliente existe.
# Con menos de una reserva nueva por hora, mirar 6 horas son 5 o 6
# comprobaciones por ejecucion.
HORAS_VENTANA = 6

ESTADOS_IGNORADOS = {"cancelled", "expired", "inquiry", "declined", "inquirynotpossible"}


def normalizar_telefono(texto):
    """Deja el numero en formato internacional, o None si no hay nada util.

    Los 891 telefonos de las llegadas de septiembre venian ya con prefijo y sin
    separadores. Se limpia igualmente porque cada canal manda lo que quiere, y
    esto tiene que cuadrar con el numero que llega por la linea: si no coincide,
    Zadarma no reconoce la llamada y todo esto no sirve de nada.
    """
    if not texto:
        return None
    limpio = re.sub(r"[^\d+]", "", str(texto))
    if not re.search(r"\d", limpio):
        return None
    if limpio.startswith("00"):
        limpio = "+" + limpio[2:]
    if not limpio.startswith("+"):
        # Sin prefijo no se puede saber el pais. Se asume España, que es de
        # donde viene la mayoria, y queda avisado para poder revisarlo.
        limpio = "+34" + limpio
        logging.warning("Zadarma: teléfono sin prefijo, se asume España: %s", texto)
    digitos = limpio[1:]
    if not digitos.isdigit() or not (8 <= len(digitos) <= 15):
        return None
    return limpio


def token_hostaway():
    respuesta = requests.post(
        URL_HOSTAWAY + "/accessTokens",
        data={
            "grant_type": "client_credentials",
            "client_id": os.environ["hostaway_client_id"],
            "client_secret": os.environ["hostaway_client_secret"],
            "scope": "general",
        },
        headers={"Content-type": "application/x-www-form-urlencoded", "Cache-control": "no-cache"},
        timeout=TIMEOUT,
    )
    respuesta.raise_for_status()
    return respuesta.json()["access_token"]


def reservas_nuevas(token, desde):
    """Reservas creadas a partir de 'desde'.

    Hostaway no filtra por fecha de creacion: 'insertedOnStartDate' se acepta
    pero se ignora, devuelve el listado entero igual. Asi que se pide ordenado
    por actividad y se filtra aqui.
    """
    respuesta = requests.get(
        URL_HOSTAWAY + "/reservations",
        headers={"Authorization": "Bearer {}".format(token)},
        params={"limit": RESERVAS_POR_LECTURA, "sortOrder": "latestActivity"},
        timeout=TIMEOUT,
    )
    respuesta.raise_for_status()
    corte = desde.strftime("%Y-%m-%d %H:%M:%S")
    return [r for r in (respuesta.json().get("result") or [])
            if (r.get("insertedOn") or "") >= corte]


def descripcion(reserva):
    """Lo que se vera en la ficha del CRM cuando llame."""
    partes = [reserva.get("listingName")]
    llegada, salida = reserva.get("arrivalDate"), reserva.get("departureDate")
    if llegada and salida:
        partes.append("{} a {}".format(llegada, salida))
    partes.append("Reserva {}".format(reserva.get("id") or ""))
    return " | ".join(p for p in partes if p)


def main(myTimer: func.TimerRequest) -> None:
    desde = datetime.datetime.now() - datetime.timedelta(hours=HORAS_VENTANA)
    clave = os.environ["zadarma_api_key"]
    secreto = os.environ["zadarma_api_secret"]

    reservas = reservas_nuevas(token_hostaway(), desde)
    logging.info("Zadarma: %s reservas creadas desde %s", len(reservas), desde)

    creados = existentes = sin_telefono = ignoradas = 0
    fallidas = []

    for reserva in reservas:
        if (reserva.get("status") or "").lower() in ESTADOS_IGNORADOS:
            ignoradas += 1
            continue

        telefono = normalizar_telefono(reserva.get("phone"))
        if not telefono:
            sin_telefono += 1
            continue

        try:
            if zadarma.buscar_por_telefono(telefono, clave, secreto):
                # Un huesped que repite ya tiene ficha. Se deja como esta: lo
                # que importa es que al llamar salga identificado.
                existentes += 1
                continue
            nombre = (reserva.get("guestName") or "").strip() or telefono
            zadarma.crear_cliente(nombre, telefono, descripcion(reserva), clave, secreto)
            creados += 1
        except zadarma.YaExiste:
            # Zadarma no admite el mismo numero en dos fichas. Si lo rechaza por
            # eso, el contacto esta guardado, que es todo lo que se queria.
            existentes += 1
        except Exception as e:
            # Cada reserva va aislada: un fallo con una no puede impedir que se
            # guarden las demas. Y la ventana solapada le da otra oportunidad
            # en la ejecucion siguiente.
            logging.error("Zadarma: fallo con la reserva %s (%s): %s", reserva.get("id"), telefono, e)
            fallidas.append(reserva.get("id"))

    logging.info("Zadarma: %s creados, %s ya existían, %s sin teléfono, %s ignoradas, %s con error",
                 creados, existentes, sin_telefono, ignoradas, len(fallidas))
    if fallidas:
        raise RuntimeError("Fallaron las reservas: {}".format(fallidas))
