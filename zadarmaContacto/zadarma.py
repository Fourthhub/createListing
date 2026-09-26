"""Cliente minimo de la API de Zadarma (CRM Teamsale).

La firma es la parte rara de esta API y tiene tres trampas que no estan en la
documentacion general, solo en la libreria oficial:

    Authorization: <clave>:<firma>
    firma = base64(hex(HMAC-SHA1(ruta + cadena + md5(cadena), secreto)))

1. El base64 NO se hace sobre los bytes del HMAC, sino sobre su representacion
   hexadecimal en texto. Viene de que la libreria oficial llama a hash_hmac()
   sin el cuarto argumento, asi que recibe una cadena hex y codifica esa cadena.
   Con los bytes crudos la API contesta 401 en todo, hasta en el saldo.

2. 'cadena' son TODOS los datos de la peticion, sean de la query o del cuerpo,
   ordenados alfabeticamente por nombre y montados como query string estilo
   http_build_query (RFC 1738: los espacios van como '+').

3. Por eso las escrituras no pueden mandar JSON. La especificacion dice
   'application/json', pero el cuerpo JSON no entra en la firma y la peticion
   sale con 401. Lo que funciona es mandar el mismo objeto aplanado a la manera
   de PHP ('customer[phones][0][phone]') como formulario, que es exactamente lo
   que se firma.

Ademas, al contrario que las rutas de la centralita, las del CRM van SIN barra
final: con ella contestan 'Not found'. Y la ruta que se firma tiene que ser
exactamente la que se pide.
"""

import base64
import hashlib
import hmac
import logging

import requests

URL = "https://api.zadarma.com"
TIMEOUT = 20

# La de identificar es la unica que necesitamos para no duplicar: busca en toda
# la agenda del CRM por numero de telefono, y es indulgente con el formato
# (encuentra la ficha igual con prefijo o sin el).
RUTA_IDENTIFICAR = "/v1/zcrm/contacts/identify"
RUTA_CLIENTES = "/v1/zcrm/customers"


class YaExiste(RuntimeError):
    """El telefono ya esta en otra ficha del CRM.

    Zadarma no admite el mismo numero en dos clientes, asi que rechaza el alta
    con 'phones: Ya en uso'. Es una segunda red por debajo de la busqueda
    previa, y cubre el hueco entre consultar y crear. No es un fallo.
    """


def _aplanar(datos, prefijo=""):
    """Convierte un objeto anidado en claves planas estilo PHP.

    {"customer": {"phones": [{"phone": "+34..."}]}} pasa a
    {"customer[phones][0][phone]": "+34..."}, que es la unica forma en que la
    API acepta y firma una escritura.
    """
    if isinstance(datos, dict):
        items = datos.items()
    elif isinstance(datos, list):
        items = enumerate(datos)
    else:
        return {prefijo: datos}

    plano = {}
    for clave, valor in items:
        nombre = "{}[{}]".format(prefijo, clave) if prefijo else str(clave)
        plano.update(_aplanar(valor, nombre))
    return plano


def _cadena(params):
    return "&".join(
        "{}={}".format(_codificar(clave), _codificar(params[clave]))
        for clave in sorted(params)
    )


def _codificar(valor):
    return requests.utils.quote(str(valor), safe="").replace("%20", "+")


def _llamar(metodo, ruta, clave, secreto, datos=None):
    params = _aplanar(datos or {})
    cadena = _cadena(params)
    md5 = hashlib.md5(cadena.encode("utf-8")).hexdigest()
    mac = hmac.new(secreto.encode("utf-8"), (ruta + cadena + md5).encode("utf-8"), hashlib.sha1)
    cabeceras = {
        "Authorization": "{}:{}".format(
            clave, base64.b64encode(mac.hexdigest().encode("utf-8")).decode()
        )
    }

    if metodo == "GET":
        respuesta = requests.get(URL + ruta, headers=cabeceras, params=params or None, timeout=TIMEOUT)
    else:
        cabeceras["Content-Type"] = "application/x-www-form-urlencoded"
        # Se manda la cadena ya construida, no el diccionario: tiene que salir
        # byte a byte igual que lo firmado, y requests reordena y codifica a su
        # manera.
        respuesta = requests.request(
            metodo, URL + ruta, headers=cabeceras, data=cadena or None, timeout=TIMEOUT
        )

    # Los errores del CRM llegan con 400 y el detalle en el cuerpo, asi que se
    # lee antes de reventar para que el registro diga algo util.
    try:
        cuerpo = respuesta.json()
    except ValueError:
        cuerpo = {}
    if respuesta.status_code >= 400 or cuerpo.get("status") == "error":
        fallos = ((cuerpo.get("data") or {}) if isinstance(cuerpo.get("data"), dict) else {})
        if "Ya en uso" in str(fallos.get("validation_errors", {}).get("phones", "")):
            raise YaExiste(str(fallos))
        raise RuntimeError(
            "Zadarma {} {}: {}".format(respuesta.status_code, ruta, cuerpo or respuesta.text[:200])
        )
    return cuerpo


def buscar_por_telefono(telefono, clave, secreto):
    """Id del cliente que ya tiene ese numero, o None.

    Es lo que evita duplicados con los huespedes que repiten.
    """
    datos = _llamar("GET", RUTA_IDENTIFICAR, clave, secreto, {"phone": telefono})
    # Cuando encuentra, 'data' es un objeto con la ficha. Cuando no encuentra,
    # 'data' es una lista vacia, no un objeto.
    ficha = datos.get("data")
    if isinstance(ficha, dict):
        return ficha.get("id")
    return None


def crear_cliente(nombre, telefono, comentario, clave, secreto):
    cliente = {
        "name": nombre,
        "status": "individual",
        "type": "potential",
        # Los 5.464 que se importaron a mano quedaron como 'personal'. Se sigue
        # igual para que la agenda sea homogenea.
        "phones": [{"type": "personal", "phone": telefono}],
    }
    if comentario:
        cliente["comment"] = comentario
    datos = _llamar("POST", RUTA_CLIENTES, clave, secreto, {"customer": cliente})
    logging.info("Zadarma: cliente creado %s", (datos.get("data") or {}).get("id") or "")
    return datos
