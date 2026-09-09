import azure.functions as func
import logging
import json
import os
import requests

from .mapeo import COL, COL_PUEBLO_PROPIETARIO, construir_payload, normalizar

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
                column_values { id text }
            }
        }
        """,
        {"itemId": [str(pulse_id)]},
    )

    items = datos.get("items") or []
    if not items:
        raise LookupError("El item {} no existe o no es accesible".format(pulse_id))

    valores = {c["id"]: (c.get("text") or "").strip() for c in items[0]["column_values"]}
    ficha = {clave: valores.get(columna, "") for clave, columna in COL.items()}
    ficha["item_id"] = items[0]["id"]
    ficha["item_name"] = items[0]["name"]

    # Las casillas de Monday llegan como 'v' cuando estan marcadas.
    for casilla in ("ascensor", "wifi", "calefaccion"):
        ficha[casilla] = bool(ficha.get(casilla))

    ficha["pueblo"] = pueblo_del_propietario(valores.get(COL["propietario"], ""))
    return ficha


def pueblo_del_propietario(propietarios):
    """Localidad tomada del propietario enlazado, si lo hay.

    El tablero de propietarios tiene la columna 'Pueblo' rellena en los 407
    items, o sea al 100%. El problema es el enlace: hoy la relacion PROPIETARIO
    esta vacia en las 118 fichas, asi que esto no devuelve nada. En cuanto se
    empiecen a enlazar, la localidad se resuelve sola sin tocar codigo.
    """
    nombres = [n.strip() for n in (propietarios or "").split(",") if n.strip()]
    if not nombres:
        return None

    try:
        datos = _monday(
            """
            query ($nombre: CompareValue!) {
                items_page_by_column_values(
                    board_id: 5073526855,
                    columns: [{column_id: "name", column_values: [$nombre]}],
                    limit: 1
                ) {
                    items { column_values(ids: ["%s"]) { text } }
                }
            }
            """ % COL_PUEBLO_PROPIETARIO,
            {"nombre": nombres[0]},
        )
        items = datos["items_page_by_column_values"]["items"]
        if items and items[0]["column_values"]:
            return items[0]["column_values"][0].get("text") or None
    except Exception as e:
        # No es motivo para abortar el alta: sin pueblo el listing se crea
        # igual, marcado como pendiente de completar.
        logging.warning("No se pudo leer el pueblo del propietario: %s", e)

    return None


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


def main(req: func.HttpRequest) -> func.HttpResponse:
    try:
        cuerpo = req.get_json()
    except ValueError:
        return func.HttpResponse("Body inválido", status_code=400)

    if "challenge" in cuerpo:
        return func.HttpResponse(json.dumps(cuerpo), mimetype="application/json")

    try:
        pulse_id = int(cuerpo["event"]["pulseId"])
    except (KeyError, TypeError, ValueError):
        return func.HttpResponse("pulseId inválido", status_code=400)

    logging.info("Alta de listing solicitada para el item %s", pulse_id)

    try:
        ficha = leer_ficha(pulse_id)
    except Exception as e:
        logging.error("No se pudo leer la ficha %s: %s", pulse_id, e)
        return func.HttpResponse("No se pudo leer la ficha en Monday", status_code=500)

    if not ficha["nombre"] or not ficha["direccion"]:
        # 34 de las 118 fichas no tienen nombre, y 25 de ellas entraron por
        # formulario. Se devuelve 200 a proposito: es un dato que falta, no un
        # fallo, y un 4xx haria que Monday reintentase en bucle.
        faltan = [c for c in ("nombre", "direccion") if not ficha[c]]
        logging.warning("Ficha %s incompleta, faltan: %s", pulse_id, faltan)
        return func.HttpResponse(
            json.dumps({"creado": False, "motivo": "faltan campos", "campos": faltan}),
            mimetype="application/json",
            status_code=200,
        )

    try:
        token = token_hostaway()
        listings = catalogo(token)

        existente = listing_existente(ficha["nombre"], listings)
        if existente:
            logging.info("Ya existe el listing %s para '%s'", existente.get("id"), ficha["nombre"])
            return func.HttpResponse(
                json.dumps({"creado": False, "motivo": "ya existia", "listingId": existente.get("id")}),
                mimetype="application/json",
                status_code=200,
            )

        payload, avisos = construir_payload(ficha, listings)
        resultado = crear_listing(payload, token)
        listing_id = resultado.get("id") if isinstance(resultado, dict) else None
        logging.info("Listing %s creado. Pendiente de revisar: %s", listing_id, avisos)

        return func.HttpResponse(
            json.dumps({"creado": True, "listingId": listing_id, "pendiente": avisos}),
            mimetype="application/json",
            status_code=200,
        )

    except Exception as e:
        logging.error("Error dando de alta el listing de la ficha %s: %s", pulse_id, e)
        return func.HttpResponse("Error interno", status_code=500)
