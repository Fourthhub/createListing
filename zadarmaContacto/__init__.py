"""Guarda el telefono de cada reserva nueva en el CRM de Zadarma.

Lo dispara un webhook de Hostaway. Sirve para que, cuando el huesped llame, en
la pantalla salga su nombre y el apartamento en el que esta, en vez de un numero
desconocido.

Antes esto lo intentaba un escenario de Make que nunca llego a funcionar porque
su webhook no se dio de alta en Hostaway. Se rehace aqui porque en temporada
entran mas de 500 reservas al mes, y Hostaway repite el aviso en cada
modificacion, con lo que el plan de Make se quedaria sin operaciones a mitad de
agosto.
"""

import json
import logging
import os
import re

import azure.functions as func

from . import zadarma

# Estados que no interesan: una consulta no es una reserva, y una cancelada o
# caducada no va a llamar a nadie.
ESTADOS_IGNORADOS = {"cancelled", "expired", "inquiry", "declined"}


def normalizar_telefono(texto):
    """Deja el numero en formato internacional, o None si no hay nada util.

    Los 454 telefonos de las reservas de este verano ya venian bien, todos con
    prefijo y sin separadores. Se limpia igualmente porque cada canal manda lo
    que quiere y esto tiene que seguir cuadrando con el numero que llega por la
    linea: si no coincide, Zadarma no reconoce la llamada y no sirve de nada.
    """
    if not texto:
        return None
    limpio = re.sub(r"[^\d+]", "", str(texto))
    if not re.search(r"\d", limpio):
        return None
    if limpio.startswith("00"):
        limpio = "+" + limpio[2:]
    if not limpio.startswith("+"):
        # Sin prefijo no se puede adivinar el pais. Se asume España, que es de
        # donde viene la mayoria, y se avisa para poder revisarlo despues.
        limpio = "+34" + limpio
        logging.warning("Telefono sin prefijo, se asume España: %s", texto)
    digitos = limpio[1:]
    if not digitos.isdigit() or not (8 <= len(digitos) <= 15):
        return None
    return limpio


def datos_reserva(cuerpo):
    """El webhook de Hostaway envuelve la reserva en 'data'.

    Se acepta tambien el objeto plano porque en las pruebas manuales se manda
    asi, y distinguirlo no cuesta nada.
    """
    if isinstance(cuerpo, dict) and isinstance(cuerpo.get("data"), dict):
        return cuerpo["data"], cuerpo.get("object")
    return cuerpo, "reservation"


def descripcion(reserva):
    """Lo que se vera en la ficha del CRM cuando llame."""
    partes = [reserva.get("listingName")]
    llegada, salida = reserva.get("arrivalDate"), reserva.get("departureDate")
    if llegada and salida:
        partes.append("{} a {}".format(llegada, salida))
    partes.append("Reserva {}".format(reserva.get("hostawayReservationId") or reserva.get("id") or ""))
    return " | ".join(p for p in partes if p)


def main(req: func.HttpRequest) -> func.HttpResponse:
    def responder(motivo, guardado=False):
        # Siempre 200. Un 4xx o un 5xx haria que Hostaway reintentase el
        # webhook en bucle, y aqui casi todo lo que puede pasar es un dato que
        # falta, no un fallo del que se pueda salir reintentando.
        logging.info("Zadarma: %s", motivo)
        return func.HttpResponse(
            json.dumps({"guardado": guardado, "motivo": motivo}),
            mimetype="application/json", status_code=200,
        )

    try:
        cuerpo = req.get_json()
    except ValueError:
        return responder("body inválido")

    reserva, objeto = datos_reserva(cuerpo)
    if objeto != "reservation" or not isinstance(reserva, dict):
        return responder("no es una reserva")

    estado = (reserva.get("status") or "").lower()
    if estado in ESTADOS_IGNORADOS:
        return responder("estado ignorado: {}".format(estado))

    telefono = normalizar_telefono(reserva.get("phone"))
    if not telefono:
        return responder("la reserva no trae teléfono")

    clave = os.environ["zadarma_api_key"]
    secreto = os.environ["zadarma_api_secret"]

    try:
        existente = zadarma.buscar_por_telefono(telefono, clave, secreto)
        if existente:
            return responder("ya existía el cliente {}".format(existente))

        nombre = (reserva.get("guestName") or "").strip() or telefono
        zadarma.crear_cliente(nombre, telefono, descripcion(reserva), clave, secreto)
        return responder("cliente creado para {}".format(nombre), guardado=True)

    except Exception as e:
        # Aqui si conviene un 500: un fallo de Zadarma se arregla reintentando,
        # y perder el telefono significa no reconocer la llamada.
        logging.error("Zadarma: fallo guardando %s: %s", telefono, e)
        return func.HttpResponse("Error guardando en Zadarma", status_code=500)
