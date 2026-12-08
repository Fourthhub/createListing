import azure.functions as func
import logging
import json
import os
import time
import uuid
from datetime import datetime, timezone

import requests

from .mapeo import (
    COL,
    COL_DNI_PROPIETARIO,
    COL_PUEBLO_PROPIETARIO,
    construir_payload,
    normalizar,
    normalizar_dni,
)

MONDAY_API_URL = "https://api.monday.com/v2"
URL_HOSTAWAY = "https://api.hostaway.com/v1"
TIMEOUT = 30


def _monday(query, variables=None):
    """Una llamada a la API de Monday, con los errores de GraphQL comprobados.

    Monday devuelve 200 con un campo 'errors' cuando la consulta falla, asi que
    raise_for_status() por si solo no detecta nada.
    """
    respuesta = requests.post(
        MONDAY_API_URL,
        json={"query": query, "variables": variables or {}},
        headers={
            # La clave se lee aqui y no al importar el modulo: si faltase el
            # ajuste, antes reventaba el worker entero al cargar y todas las
            # peticiones morian con un error de importacion sin explicacion.
            "Authorization": os.environ["monday_api_key"],
            "Content-Type": "application/json",
        },
        timeout=TIMEOUT,
    )
    respuesta.raise_for_status()
    datos = respuesta.json()
    if datos.get("errors"):
        raise RuntimeError("Monday devolvio errores: {}".format(datos["errors"]))
    return datos["data"]


def leer_ficha(pulse_id):
    """Lee un item de FICHAS APARTAMENTOS y lo deja en un dict plano."""
    datos = _monday(
        """
        query ($itemId: [ID!]) {
            items(ids: $itemId) {
                id
                name
                column_values {
                    id
                    text
                    ... on BoardRelationValue {
                        display_value
                        linked_item_ids
                    }
                }
            }
        }
        """,
        {"itemId": [str(pulse_id)]},
    )

    items = datos.get("items") or []
    if not items:
        raise LookupError("El item {} no existe o no es accesible".format(pulse_id))

    # Se guarda la columna entera y no solo su 'text' porque las columnas de
    # relacion necesitan los otros dos campos: ver mas abajo.
    columnas = {c["id"]: c for c in items[0]["column_values"]}
    valores = {cid: (c.get("text") or "").strip() for cid, c in columnas.items()}

    ficha = {clave: valores.get(columna, "") for clave, columna in COL.items()}
    ficha["item_id"] = items[0]["id"]
    ficha["item_name"] = items[0]["name"]

    # Las casillas de Monday llegan como 'v' cuando estan marcadas.
    for casilla in ("ascensor", "wifi", "calefaccion"):
        ficha[casilla] = bool(ficha.get(casilla))

    # PROPIETARIO es una columna de relacion, y en esas la API devuelve
    # 'text': null SIEMPRE. El nombre viene en 'display_value' y los ids de los
    # items enlazados en 'linked_item_ids'. Leerla por 'text' como el resto
    # dejaba el propietario vacio en las 263 fichas que lo tienen puesto, y con
    # el propietario vacio se perdian el contacto, la ciudad, el codigo postal,
    # las coordenadas y la oficina.
    relacion = columnas.get(COL["propietario"]) or {}
    propietario = datos_del_propietario(relacion.get("linked_item_ids") or [])

    # Si la consulta al propietario falla, el display_value sirve al menos para
    # el nombre del contacto.
    ficha["propietario"] = (
        propietario.get("nombre")
        or (relacion.get("display_value") or "").split(",")[0].strip()
    )
    ficha["pueblo"] = propietario.get("pueblo")
    ficha["dni"] = propietario.get("dni")
    return ficha


def datos_del_propietario(linked_item_ids):
    """Nombre, pueblo y DNI del propietario enlazado. {} si no se puede leer.

    Se resuelve por id de item, no buscando por nombre. Dos razones:

      - La relacion PROPIETARIO apunta a cuatro tableros (2025, INTERESADOS
        2025, 2026 y PROPIETARIOS 2027). Buscar por nombre en uno solo dejaba
        fuera a los enlazados en los otros tres.
      - Los nombres no coinciden entre tableros. De las fichas que enlazan
        contra '2025', solo 17 de 34 existen con el mismo nombre en 2027: el
        resto se llaman distinto ('Alvaro Noja' frente a 'Alvaro Noja FLOWER Y
        BEACH'). Por id da igual como se llamen y de que tablero sean.

    'Pueblo' esta relleno en los 726 propietarios de los dos tableros con
    items, o sea al 100%, asi que la localidad se resuelve siempre. El DNI solo
    lo tienen 137, por eso se avisa cuando falta en vez de dar por hecho que
    esta.
    """
    if not linked_item_ids:
        return {}

    try:
        datos = _monday(
            """
            query ($ids: [ID!]) {
                items(ids: $ids) {
                    name
                    column_values(ids: ["%s", "%s"]) { id text }
                }
            }
            """ % (COL_PUEBLO_PROPIETARIO, COL_DNI_PROPIETARIO),
            # La relacion admite varios propietarios; se usa el primero, que es
            # el mismo criterio que ya se seguia para el nombre del contacto.
            {"ids": [str(linked_item_ids[0])]},
        )
        items = datos.get("items") or []
        if not items:
            return {}

        valores = {c["id"]: (c.get("text") or "").strip() for c in items[0]["column_values"]}
        return {
            "nombre": (items[0].get("name") or "").strip(),
            "pueblo": valores.get(COL_PUEBLO_PROPIETARIO) or None,
            "dni": normalizar_dni(valores.get(COL_DNI_PROPIETARIO)),
        }
    except Exception as e:
        # No es motivo para abortar el alta: el listing se crea igual, marcado
        # como pendiente de completar.
        logging.warning("No se pudieron leer los datos del propietario: %s", e)
        return {}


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


def catalogo(token):
    """Todos los listings de la cuenta. Sirve para dos cosas a la vez."""
    respuesta = requests.get(
        URL_HOSTAWAY + "/listings",
        headers={"Authorization": "Bearer {}".format(token)},
        params={"limit": 500},
        timeout=TIMEOUT,
    )
    respuesta.raise_for_status()
    return respuesta.json().get("result", [])


def listing_existente(nombre, listings):
    """Busca un listing con ese internalListingName.

    Es lo que evita duplicados: Monday reintenta el webhook cuando no recibe
    respuesta a tiempo, y sin esta comprobacion cada reintento creaba otro
    listing identico en Hostaway.
    """
    buscado = normalizar(nombre)
    for listing in listings:
        if normalizar(listing.get("internalListingName")) == buscado:
            return listing
    return None


def crear_listing(payload, token):
    respuesta = requests.post(
        URL_HOSTAWAY + "/listings",
        headers={"Authorization": "Bearer {}".format(token), "Content-Type": "application/json"},
        data=json.dumps(payload),
        timeout=TIMEOUT,
    )
    logging.info("Hostaway respondio %s", respuesta.status_code)

    # Antes solo se aceptaba 201. Hostaway responde 200 en el resto de la API y
    # la documentacion no fija el codigo del alta, asi que con 200 se daba por
    # fallida una creacion que si habia funcionado.
    if respuesta.status_code not in (200, 201):
        raise RuntimeError(
            "Hostaway rechazo el alta: {} {}".format(respuesta.status_code, respuesta.text)
        )

    cuerpo = respuesta.json()
    if cuerpo.get("status") == "fail":
        raise RuntimeError("Hostaway rechazo el alta: {}".format(cuerpo))
    return cuerpo.get("result") or cuerpo


# --- Respuestas HTTP -------------------------------------------------------
# La vista "Ficha propietario" de Monday es la unica que llama a esta funcion, y
# lee el resultado para contarselo a quien pulsa el boton. Hay dos cosas que
# condicionan la forma de la respuesta:
#
#   1. Si la respuesta NO es 2xx, la vista solo muestra los primeros 120
#      caracteres del cuerpo. Por eso 'mensaje' va primero: es lo unico que se
#      ve seguro, y tiene que estar escrito para una persona, no para un log.
#   2. La vista ya mira 'creado', 'motivo' ("ya existia" / "faltan campos"),
#      'campos', 'listingId' y 'pendiente'. Esas claves se mantienen tal cual
#      para no romperla; lo nuevo se anade al lado.
MAX_DETALLE = 600


def _respuesta(estado, codigo, mensaje, ejecucion, **extra):
    """Cuerpo JSON uniforme. 'mensaje' primero, por el recorte de 120 letras."""
    cuerpo = {"mensaje": mensaje, "codigo": codigo}
    cuerpo.update(extra)
    cuerpo["ejecucion"] = ejecucion
    return func.HttpResponse(
        json.dumps(cuerpo, ensure_ascii=False),
        mimetype="application/json",
        status_code=estado,
    )


def _detalle(e):
    """Tipo y texto de la excepcion, recortado. Es lo que se pega en un parte."""
    texto = str(e).replace("\n", " ").strip()
    if len(texto) > MAX_DETALLE:
        texto = texto[:MAX_DETALLE] + "…"
    return "{}: {}".format(type(e).__name__, texto) if texto else type(e).__name__


def main(req: func.HttpRequest) -> func.HttpResponse:
    # Id propio en lugar del de Azure: no hace falta cambiar la firma de main
    # para que el runtime inyecte el contexto, y con esto basta para encontrar
    # la ejecucion en los logs, porque se escribe en todas las lineas.
    ejec = {"id": uuid.uuid4().hex[:12], "momento": datetime.now(timezone.utc).isoformat()}
    arranque = time.monotonic()

    def responder(estado, codigo, mensaje, **extra):
        ejec["ms"] = int((time.monotonic() - arranque) * 1000)
        return _respuesta(estado, codigo, mensaje, ejec, **extra)

    try:
        cuerpo = req.get_json()
    except ValueError:
        logging.warning("[%s] cuerpo no es JSON", ejec["id"])
        return responder(
            400, "cuerpo_invalido",
            "La petición no lleva un JSON válido con el id de la ficha dentro "
            "de event.pulseId.",
            paso="leer_peticion",
        )

    if "challenge" in cuerpo:
        # Alta del webhook en Monday: hay que devolver el reto tal cual.
        return func.HttpResponse(json.dumps(cuerpo), mimetype="application/json")

    try:
        pulse_id = int(cuerpo["event"]["pulseId"])
    except (KeyError, TypeError, ValueError):
        logging.warning("[%s] pulseId invalido en %s", ejec["id"], cuerpo)
        return responder(
            400, "pulse_id_invalido",
            "No llega el id de la ficha (event.pulseId) o no es un número.",
            paso="leer_peticion",
            recibido=str(cuerpo)[:200],
        )

    ejec["pulseId"] = pulse_id
    logging.info("[%s] Alta de listing solicitada para el item %s", ejec["id"], pulse_id)

    try:
        ficha = leer_ficha(pulse_id)
    except LookupError as e:
        logging.error("[%s] ficha %s inaccesible: %s", ejec["id"], pulse_id, e)
        return responder(
            404, "ficha_no_encontrada",
            "La ficha {} no existe en Monday o la app no tiene acceso.".format(pulse_id),
            paso="leer_ficha", detalle=_detalle(e),
        )
    except Exception as e:
        logging.error("[%s] fallo leyendo la ficha %s: %s", ejec["id"], pulse_id, e)
        return responder(
            502, "monday_no_responde",
            "Monday no ha devuelto la ficha. No se ha creado nada en Hostaway; "
            "se puede repetir sin riesgo.",
            paso="leer_ficha", detalle=_detalle(e),
        )

    ejec["ficha"] = ficha.get("nombre") or ficha.get("item_name")

    if not ficha["nombre"] or not ficha["direccion"]:
        # 34 de las 118 fichas no tienen nombre, y 25 de ellas entraron por
        # formulario. Se devuelve 200 a proposito: es un dato que falta, no un
        # fallo, y un 4xx haria que Monday reintentase en bucle.
        faltan = [c for c in ("nombre", "direccion") if not ficha[c]]
        etiquetas = {"nombre": "Nombre Del Apartamento", "direccion": "Direccion exacta"}
        logging.warning("[%s] ficha %s incompleta, faltan: %s", ejec["id"], pulse_id, faltan)
        return responder(
            200, "ficha_incompleta",
            "No se ha creado: la ficha no tiene {}.".format(
                " ni ".join(etiquetas[c] for c in faltan)),
            paso="validar_ficha",
            creado=False, motivo="faltan campos", campos=faltan,
            columnas=[etiquetas[c] for c in faltan],
        )

    try:
        token = token_hostaway()
    except Exception as e:
        logging.error("[%s] fallo pidiendo el token de Hostaway: %s", ejec["id"], e)
        return responder(
            502, "hostaway_sin_token",
            "Hostaway no ha dado acceso. No se ha creado nada; se puede repetir.",
            paso="token_hostaway", detalle=_detalle(e),
        )

    try:
        listings = catalogo(token)
    except Exception as e:
        logging.error("[%s] fallo leyendo el catalogo de Hostaway: %s", ejec["id"], e)
        return responder(
            502, "hostaway_sin_catalogo",
            "No se ha podido leer la lista de anuncios de Hostaway. No se ha "
            "creado nada; se puede repetir.",
            paso="catalogo_hostaway", detalle=_detalle(e),
        )

    existente = listing_existente(ficha["nombre"], listings)
    if existente:
        logging.info("[%s] ya existe el listing %s para '%s'",
                     ejec["id"], existente.get("id"), ficha["nombre"])
        return responder(
            200, "ya_existia",
            "Ya hay un anuncio en Hostaway con ese nombre (id {}). No se ha "
            "creado otro.".format(existente.get("id")),
            paso="buscar_duplicado",
            creado=False, motivo="ya existia", listingId=existente.get("id"),
            internalListingName=existente.get("internalListingName"),
        )

    try:
        payload, avisos = construir_payload(ficha)
    except Exception as e:
        # Un fallo aqui es un dato de la ficha que el mapeo no sabe tratar, no
        # un problema de Hostaway. Se distingue para no mandar a nadie a mirar
        # Hostaway en balde.
        logging.exception("[%s] fallo montando el payload de la ficha %s", ejec["id"], pulse_id)
        return responder(
            500, "payload_invalido",
            "Hay un dato de la ficha que la función no sabe traducir, así que "
            "no se ha llamado a Hostaway. No se ha creado nada.",
            paso="construir_payload", detalle=_detalle(e),
        )

    try:
        resultado = crear_listing(payload, token)
    except Exception as e:
        logging.error("[%s] Hostaway rechazo el alta de la ficha %s: %s", ejec["id"], pulse_id, e)
        return responder(
            502, "hostaway_rechaza_alta",
            "Hostaway ha rechazado el alta. Comprueba en Hostaway que no se "
            "haya creado a medias antes de repetir.",
            paso="crear_listing", detalle=_detalle(e),
            campos_enviados=len(payload),
        )

    listing_id = resultado.get("id") if isinstance(resultado, dict) else None
    logging.info("[%s] listing %s creado. Pendiente de revisar: %s",
                 ejec["id"], listing_id, avisos)
    return responder(
        200, "creado",
        "Anuncio creado en Hostaway con el id {}.{}".format(
            listing_id,
            " Quedan {} cosas por completar a mano.".format(len(avisos)) if avisos else
            " No queda nada pendiente."),
        paso="crear_listing",
        creado=True, listingId=listing_id, pendiente=avisos,
        internalListingName=payload.get("internalListingName"),
        campos_enviados=len(payload),
    )
