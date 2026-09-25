"""Cliente minimo de la API de Zadarma (CRM Teamsale).

La firma es la parte rara de esta API y no esta en la documentacion general,
solo en la especificacion OpenAPI:

    Authorization: <clave>:<firma>
    firma = base64(HMAC-SHA1(ruta + parametros + md5(parametros), secreto))

'parametros' son los de la peticion ordenados por nombre y montados como una
query string. En las llamadas con cuerpo JSON no hay parametros, asi que la
cadena va vacia y se firma el md5 de la cadena vacia. Es lo que dice la formula
al pie de la letra.
"""

import base64
import hashlib
import hmac
import json
import logging

import requests

URL = "https://api.zadarma.com"
TIMEOUT = 20

# La de identificar es la unica que necesitamos para no duplicar: busca en toda
# la agenda del CRM por numero de telefono.
RUTA_IDENTIFICAR = "/v1/zcrm/contacts/identify"
RUTA_CLIENTES = "/v1/zcrm/customers"


def _firma(ruta, parametros, clave, secreto):
    cadena = "&".join("{}={}".format(k, requests.utils.quote(str(parametros[k]), safe=""))
                      for k in sorted(parametros))
    md5 = hashlib.md5(cadena.encode("utf-8")).hexdigest()
    mac = hmac.new(secreto.encode("utf-8"), (ruta + cadena + md5).encode("utf-8"), hashlib.sha1)
    return "{}:{}".format(clave, base64.b64encode(mac.digest()).decode())


def _llamar(metodo, ruta, clave, secreto, parametros=None, cuerpo=None):
    parametros = parametros or {}
    cabeceras = {"Authorization": _firma(ruta, parametros, clave, secreto)}
    if cuerpo is not None:
        cabeceras["Content-Type"] = "application/json"
    respuesta = requests.request(
        metodo, URL + ruta, headers=cabeceras, params=parametros or None,
        data=json.dumps(cuerpo) if cuerpo is not None else None, timeout=TIMEOUT,
    )
    respuesta.raise_for_status()
    datos = respuesta.json()
    # Zadarma responde 200 con status 'error' en el cuerpo, asi que
    # raise_for_status() por si solo no detecta nada.
    if datos.get("status") == "error":
        raise RuntimeError("Zadarma: {}".format(datos.get("message") or datos))
    return datos


def buscar_por_telefono(telefono, clave, secreto):
    """Id del cliente que ya tiene ese numero, o None.

    Es lo que evita duplicados: Hostaway manda el webhook tambien cuando se
    modifica la reserva, y un huesped que repite llega varias veces.
    """
    datos = _llamar("GET", RUTA_IDENTIFICAR, clave, secreto, {"phone": telefono})
    for contacto in (datos.get("contacts") or []):
        if contacto.get("customer_id"):
            return contacto["customer_id"]
        if contacto.get("id") and contacto.get("type") == "customer":
            return contacto["id"]
    return None


def crear_cliente(nombre, telefono, comentario, clave, secreto):
    cliente = {
        "name": nombre,
        "phones": [{"type": "mobile", "phone": telefono}],
    }
    if comentario:
        cliente["comment"] = comentario
    datos = _llamar("POST", RUTA_CLIENTES, clave, secreto, cuerpo={"customer": cliente})
    logging.info("Zadarma: cliente creado %s", datos.get("customer_id") or datos.get("id") or "")
    return datos
