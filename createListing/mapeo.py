"""Mapeo entre el tablero FICHAS APARTAMENTOS de Monday y el alta de listings
en Hostaway.

Todas las tablas de este modulo estan derivadas de datos reales, no inventadas:

  - LOCALIDADES sale de los 253 listings que existen hoy en Hostaway: para cada
    ciudad se toma el codigo postal mas frecuente y la mediana de lat/lng.
  - TIPO_VIVIENDA usa los propertyTypeId que la cuenta ya utiliza (208 de 253
    son 1/Apartment, 29 son 2/House, 4 son 10/Townhouse).
  - Los ids de AMENIDADES salen del catalogo /v1/amenities de Hostaway.

Separado de __init__.py para poder probarlo sin levantar Azure Functions.
"""

import re
import unicodedata

# --- Localidades -----------------------------------------------------------
# ciudad -> (codigo postal, lat, lng). Mediana de los listings reales de cada
# una, que para pueblos de este tamano cae dentro del casco urbano.
LOCALIDADES = {
    "isla": ("Isla", "39195", 43.49711, -3.54708),
    "noja": ("Noja", "39180", 43.48193, -3.52352),
    "somo": ("Somo", "39140", 43.45361, -3.74338),
    "ajo": ("Ajo", "39170", 43.48429, -3.61204),
    "san miguel de meruelo": ("San Miguel de Meruelo", "39192", 43.45396, -3.57461),
    "san mames de meruelo": ("San Mamés de Meruelo", "39192", 43.45083, -3.58085),
    "santona": ("Santoña", "39740", 43.44119, -3.45737),
    "argonos": ("Argoños", "39197", 43.45596, -3.49103),
    "pedrena": ("Pedreña", "39130", 43.44217, -3.76855),
    "guemes": ("Güemes", "39191", 43.45571, -3.63199),
    "arnuero": ("Arnuero", "39195", 43.50158, -3.58011),
    "castillo": ("Castillo", "39193", 43.46212, -3.54400),
    "castillo siete villas": ("Castillo Siete Villas", "39193", 43.45775, -3.55491),
    "berria": ("Berria", "39740", 43.46156, -3.46989),
    "suesa": ("Suesa", "39150", 43.43899, -3.70343),
    "entrambasaguas": ("Entrambasaguas", "39715", 43.38343, -3.67446),
    "bareyo": ("Bareyo", "39170", 43.46789, -3.59983),
    "ancillo": ("Ancillo", "39197", 43.45059, -3.49083),
    "villaverde de pontones": ("Villaverde de Pontones", "39793", 43.41338, -3.69853),
    "loredo": ("Loredo", "39160", 43.46138, -3.71931),
    "helgueras": ("Helgueras", "39180", 43.47193, -3.50631),
}

# Etiquetas de la columna "Pueblo" del tablero de propietarios que no coinciden
# literalmente con ninguna ciudad de Hostaway.
ALIAS_LOCALIDAD = {
    "meruelo": "san miguel de meruelo",
    "pontones": "villaverde de pontones",
}

# --- Oficinas --------------------------------------------------------------
# Cada listing lleva en campos personalizados la oficina que le corresponde, y
# el reparto por pueblo es limpio: de los 253 listings solo hay 1 excepcion (un
# apartamento de Isla asignado a Somo). Se rellena por localidad.
OFICINA_ISLA = {
    "direccion": "Avenida Juan Hormaechea 58, Isla",
    "maps": "https://maps.app.goo.gl/GMb4KJbQG4moxLrN6",
    "tag": 68360,   # etiqueta 'Oficina Isla'
}
OFICINA_SOMO = {
    "direccion": "Av. Trasmiera, 5, Local 9B, 39140 Somo, Cantabria",
    "maps": "https://maps.app.goo.gl/RsTzHNgfaYWjVFXT9",
    "tag": 68359,   # etiqueta 'Oficina Somo'
}
OFICINA_POR_LOCALIDAD = {
    "somo": OFICINA_SOMO,
    "ajo": OFICINA_SOMO,
    "pedrena": OFICINA_SOMO,
    "guemes": OFICINA_SOMO,
    "suesa": OFICINA_SOMO,
    "entrambasaguas": OFICINA_SOMO,
    "bareyo": OFICINA_SOMO,
    "villaverde de pontones": OFICINA_SOMO,
    "loredo": OFICINA_SOMO,
}
OFICINA_POR_DEFECTO = OFICINA_ISLA

CAMPO_DIRECCION_OFICINA = 58256
CAMPO_MAPS_OFICINA = 58257
CAMPO_MAPS_APARTAMENTO = 57873
CAMPO_SERIE_FACTURACION = 57829

# --- Tarifas ---------------------------------------------------------------
# Se ven con GET /v1/listings?includeResources=1; sin ese parametro Hostaway
# devuelve listingFeeSetting vacio y parece que no hay ninguna.
#
# La de la cuna la tienen los 253 listings, y no es decorativa: es la que hace
# que aparezca el cargo 'Cuna' en la reserva, que es justo lo que lee la funcion
# de los perros para decidir si hay que llevar una. Un listing creado sin ella
# nunca generaria ese cargo y la cuna no se automatizaria.
TARIFAS_FIJAS = [
    {
        "feeType": "otherFees",
        "feeTitle": "Cuna",
        "feeDescription": "Si viaja con un bebé dispondremos de una cuna en su alojamiento bajo demanda. 8€/noche",
        "feeAppliedPer": "night",
        "amount": 8,
        "amountType": "flat",
        "isMandatory": 0,
        "isQuantitySelectable": 0,
        "appearsIn": ["bookingEngine", "guestPortalPayment", "guestPortalConfirmed", "guestStay", "arrivalForm"],
    },
    {
        "feeType": "lateCheckoutFee",
        "feeTitle": "",
        "feeAppliedPer": "reservation",
        "amount": 20,
        "amountType": "flat",
        "isMandatory": 0,
        "isQuantitySelectable": 0,
        # Vacio a proposito: el late checkout no se muestra al huesped en
        # ninguna pantalla, y asi lo tienen 252 de los 253 listings.
        "appearsIn": [],
    },
]

# La de mascota solo la tienen 157 de 253, siempre a 35 euros. Depende de lo que
# se haya acordado con el propietario, asi que no se pone automaticamente.
TARIFA_MASCOTA = {
    "feeType": "petFee",
    "feeTitle": "Mascota",
    "feeDescription": "El coste de la mascota es de 35 euros. Máximo de 1 mascota por reserva.",
    "feeAppliedPer": "reservation",
    "amount": 35,
    "amountType": "flat",
    "isMandatory": 0,
    "isQuantitySelectable": 0,
    "appearsIn": ["bookingEngine", "guestPortalPayment", "guestPortalConfirmed", "guestStay", "arrivalForm"],
}

# --- Tipo de vivienda ------------------------------------------------------
TIPO_VIVIENDA = {
    "apartamento": 1,          # Apartment
    "casa independiente": 2,   # House
    "adosado": 10,             # Townhouse
}
TIPO_VIVIENDA_POR_DEFECTO = 1

# Booking.com exige un nombre de habitacion y lo tienen los 253 listings, asi
# que uno nuevo saldria sin el. Solo se deduce con seguridad para los
# apartamentos: 205 de los 208 de tipo 1 ponen "Apartment". En casas y adosados
# el reparto esta mezclado (Holiday Home, Double Room with Park View...) y no
# hay convencion clara, asi que ahi se deja vacio y se avisa.
HABITACION_BOOKINGCOM = {1: "Apartment", 24: "Chalet"}

# --- Amenidades ------------------------------------------------------------
# ids del catalogo /v1/amenities de Hostaway.
AMENIDAD_WIFI = [2, 3]        # Internet, Wireless
AMENIDAD_ASCENSOR = [15]      # Elevator
AMENIDAD_CALEFACCION = [18]   # Heating
AMENIDAD_COCINA = [7]         # Kitchen

# Columna "Garaje" de Monday (una sola opcion). Tabla acordada el 11/12/2026:
#   Garaje privado   -> cubierto, solo para el huesped
#   Privado exterior -> plaza propia al aire libre (entrada, parcela o campa)
#   Comunitario      -> al aire libre en la urbanizacion, sin plaza asignada
#   No               -> sin aparcamiento
# Las tres ultimas claves son etiquetas antiguas, hoy desactivadas en Monday y
# sin uso; se dejan por si alguna vuelve a aparecer.
GARAJE = {
    "garaje privado": [111, 314, 39],    # Garage, Private parking, Free parking
    "privado exterior": [314, 39],       # Private parking, Free parking
    "comunitario": [39],                 # Free parking
    "no": [],
    "plaza parking privada exterior": [314, 39],
    "campa": [314, 39],
    "parking comunitario": [39],
}

# Columna "Exterior" de Monday: desplegable con seleccion multiple.
# El catalogo no tiene "Terrace". La terraza va al 45 "Balcony", que es lo que
# ya se hace en la cuenta: de los 157 anuncios que hablan de terraza (y no de
# balcon), 140 llevan el 45 y solo 2 el 67 "Deck patio uncovered". En Airbnb el
# 45 sale como "Patio o balcon". Medido el 10/12/2026.
EXTERIOR = {
    "jardin": [72],                   # Garden or backyard
    "terraza": [45],                  # Balcony
    "balcon": [45],                   # Balcony
}

EQUIPAMIENTO_COCINA = {
    "horno": [59],                    # Oven
    "lavavajillas": [57],             # Dishwasher
    "lavadora": [13],                 # Washing Machine
    "micro": [58],                    # Microwave
    "microondas": [58],
    "micro con horno": [58, 59],
    "vitroceramica": [68],            # Stove
    "cocina 2 fuegos": [68],
    "nevera bajo mostrador": [358],   # Mini fridge
    "nevera combi": [69],             # Refrigerator
    "cafetera": [61],                 # Coffee/tea maker
    "plancha": [32],                  # Iron
    "tostador": [56],                 # Toaster
    "batidora": [355],                # Blender
    "menaje": [74],                   # Kitchen utensils
    "extractor": [],                  # sin equivalente en el catalogo
    "independiente": [],              # describe el tipo de cocina, no un equipamiento
}

# --- Columnas del tablero FICHAS APARTAMENTOS (1611899455) ------------------
COL = {
    "nombre": "texto__1",
    "direccion": "texto5__1",
    "tipo_vivienda": "label__1",
    "plazas": "n_meros__1",
    "dormitorios": "n_meros4__1",
    "banos": "n_meros5__1",
    "ascensor": "verificar__1",
    "wifi": "verificar1__1",
    "calefaccion": "boolean_mkqqxv3r",
    "garaje": "men__desplegable3__1",
    "cocina": "men__desplegable1__1",
    "exterior": "dropdown_mm9xhwp6",   # Jardin / Terraza / Balcon, multiple
    "propietario": "board_relation_mkv3wjxp",
    # "Se ha hablado de perro? Cantidad a declarar? Alguna nota adicional"
    "mascotas": "texto_largo__1",
    # Columna "Mascotas" (Si / No / vacio). Es el dato bueno: un desplegable
    # cerrado en lugar de adivinar de la nota de texto libre.
    "mascotas_col": "color_mm9s2pgw",
    "licencia": "text_mm9r5m9j",
    "tipo_licencia": "color_mm9rz3e",
}

# --- Licencia turistica ----------------------------------------------------
# La columna "Tipo de licencia" de Monday es un desplegable cerrado con dos
# valores, VUT y ATH. En Hostaway propertyLicenseType es texto libre, y de los
# 6 listings que lo tienen puesto cuatro escriben la vivienda de uso turistico
# en letra ('vivienda uso turistico', 'VIVIENDA DE USO TURISTICO'), uno el
# extrahotelero y otro tiene una fecha metida por error. Se mandan en letra y
# en una sola forma, que es lo unico que hace el campo utilizable para filtrar.
TIPO_LICENCIA = {
    "vut": "Vivienda de uso turístico",
    "ath": "Apartamento turístico extrahotelero",
}

# Columnas de los tableros de propietarios. Los cuatro tableros a los que
# apunta la relacion PROPIETARIO (2025, INTERESADOS 2025, 2026 y PROPIETARIOS
# 2027) comparten el mismo juego de columnas, asi que estos dos ids valen para
# los cuatro y se puede resolver por id de item sin saber de que tablero es.
COL_PUEBLO_PROPIETARIO = "label__1"
COL_DNI_PROPIETARIO = "texto_mkn1qvhq"

# --- Mascotas --------------------------------------------------------------
# Los apartamentos que admiten perro se filtran por la etiqueta 'pet', que hoy
# llevan 151 de los 253 listings.
ETIQUETA_MASCOTA = 74985
MAX_MASCOTAS = 1   # regla de la casa: cuando admite mascota, siempre 1
# El petFee del listing y airbnbPetFeeAmount valen 35 en los 156 y 157 listings
# que los tienen, sin una sola excepcion: flat, por reserva, no obligatorio.
TARIFA_MASCOTA = 35

# Esto es el RESPALDO. Desde el 06/12/2026 Monday tiene la columna "Mascotas"
# (Si / No), que es la que manda; ver decidir_mascotas. Estos patrones solo se
# usan cuando esa columna esta vacia, que hoy son 51 de las 276 fichas.
#
# Leen la columna de texto libre "Se ha hablado de perro?...", rellena en 90
# fichas. Las respuestas repiten unas pocas formas ("Perros si", "Mascotas no",
# "acepta mascota"), asi que se leen con patrones y lo que no encaje se deja sin
# decidir en vez de suponer.
#
# OJO, fallo conocido y sin arreglar por decision de Diego: la lista del 'no'
# cubre 'aceptar' y 'querer' pero NO 'admitir' ni 'permitir', y los patrones del
# 'si' si los cubren y no estan anclados, asi que "No se admiten perros"
# devuelve True. Hoy no afecta a ninguna ficha real (ninguna niega con esos dos
# verbos) y la columna lo ha dejado en segundo plano. El arreglo seria sustituir
# los dos primeros patrones del 'no' por uno solo:
#   r"no\s+(?:se\s+)?(?:acept|admit|permit|quier)\w*[^.\n]{0,20}(?:perro|mascota|animal)"
#
# El 'no' manda sobre el 'si'. Una ficha real dice "NO ACEPTA PERROS PORQUE ES
# ALERGICO" y contiene las dos palabras: equivocarse hacia el si significa
# publicar como pet-friendly una casa cuyo dueno no lo quiere.
_MASCOTA_NO = [
    r"no\s+(?:se\s+)?acept\w*\s+(?:a\s+)?(?:perro|mascota)",
    r"no\s+quieren\s+(?:perro|mascota)",
    r"\bno\s+(?:perro|mascota)\w*",
    # "Mascotas no" es un no, pero "mascotas no se ha hablado, asi que si" es un
    # si: ahi el 'no' va con el hablar, no con la mascota.
    r"(?:perro|mascota)\w*[\s,:;/]*[\s,.:;/]no\b(?!\s*se\s+(?:ha\s+)?habl)",
]
# El si solo cuenta si la palabra afirmativa esta en la misma frase que la
# mascota. "No se ha hablado de perros. Declarar 100%" no dice nada del perro, y
# una ventana que cruzara el punto o el salto de linea lo leeria mal.
# 'declarar' corta la ventana: en "no se ha hablado de perro, declarar todo si se
# ha hablado" el si es de la cantidad a declarar y no de la mascota.
_MASCOTA_SI = [
    r"(?:perro|mascota)\w*(?:(?!declar)[^.\n]){0,40}\b(?:si|permit\w*)\b",
    r"\bsi\b[^.\n]{0,20}(?:perro|mascota)",
    r"(?:permit\w*|admit\w*)[^.\n]{0,20}(?:perro|mascota)",
]


def decidir_mascotas(ficha):
    """(True / False / None, de donde sale) para la politica de mascotas.

    Manda la columna "Mascotas" de Monday, que es un desplegable cerrado de dos
    valores. Solo si esta vacia se recurre a interpretar la nota de texto libre,
    que es una suposicion y se marca como tal en los avisos.

    Reparto hoy en las 276 fichas: 143 'Si', 82 'No', 51 vacias. Antes de la
    columna, la nota solo permitia decidir 45 de las 90 que la tienen escrita,
    asi que la columna cubre mucho mas y sin interpretar nada.
    """
    col = normalizar(ficha.get("mascotas_col"))
    if col == "si":        # normalizar quita el acento: 'Si' -> 'si'
        return True, "columna"
    if col == "no":
        return False, "columna"
    return acepta_mascotas(ficha.get("mascotas")), "nota"


def _plano(texto):
    """Minusculas y sin acentos, conservando puntuacion y saltos de linea."""
    texto = unicodedata.normalize("NFD", texto or "")
    return texto.encode("ascii", "ignore").decode().lower()


def acepta_mascotas(texto):
    """True, False, o None si la ficha no lo dice de forma reconocible."""
    t = _plano(texto)
    if not t.strip():
        return None

    # Linea a linea: estas fichas son listas de una cosa por renglon, y un
    # patron que cruzara el salto leeria "Wifi no / Aceptan mascotas" como un no.
    lineas = t.split("\n")
    if any(re.search(p, l) for l in lineas for p in _MASCOTA_NO):
        return False

    # 'acepta' en esta columna siempre se refiere a la mascota, nunca a lo que
    # se declara, pero se exige que el texto hable de perros para no confundirlo
    # con un futuro "acepta declarar el 100%".
    if re.search(r"perro|mascota", t) and re.search(r"\bacept\w*", t):
        return True
    # Hay una ficha cuyo texto entero es 'Acepta'.
    if re.fullmatch(r"\s*acepta\w*\s*[.,]?\s*", t):
        return True

    if any(re.search(p, t) for p in _MASCOTA_SI):
        return True
    return None

CONECTORES = {"de", "del", "la", "las", "el", "los", "y", "en"}

# --- Recargos de canal -----------------------------------------------------
# Ya no se mandan en el alta, ver el comentario en construir_payload. Se deja
# aqui el dato historico por si vuelven a ser escribibles: el recargo de Airbnb
# paso de 1.16 a 1.17 a mitad de 2025 (1.16 hasta mayo, transicion en junio y
# julio, y 1.17 en los 56 listings creados en 2026 sin una sola excepcion), asi
# que nunca conviene dejarlo a fuego.


def normalizar(texto):
    """Minusculas, sin acentos y sin puntuacion, para comparar."""
    texto = unicodedata.normalize("NFD", texto or "")
    texto = texto.encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-zA-Z0-9]+", " ", texto).lower().split())


def normalizar_licencia(texto):
    """Deja el numero de licencia en una sola forma, o None si no hay dato.

    Los 156 numeros que hay hoy en Hostaway estan escritos de catorce maneras
    distintas: 'G-105677', 'G101875', 'g-272233', 'G- 1342', 'G 101586',
    'Licencia  G-105518', y hasta 'En tramite' y '2023CU'. Eso hace el campo
    inservible para buscar o cruzar, asi que lo que entre por Monday se manda
    siempre con la misma forma: 'G-' y los digitos.

    Solo se toca el prefijo, las mayusculas y los espacios. Los digitos se
    dejan EXACTOS, ceros delante incluidos: 'G-000204' no se convierte en
    'G-204'. Es un identificador oficial y recortarlo lo cambia.

    Tampoco se valida la longitud: la descripcion de la columna dice
    'G-123456', pero de los 94 numeros puestos en Monday solo 68 tienen seis
    digitos; hay de cuatro a siete. Un numero corto puede ser legitimo, y
    rechazarlo seria perder el dato. Se avisa aparte.
    """
    texto = (texto or "").strip()
    if not texto:
        return None

    limpio = re.sub(r"(?i)^licencia\s*", "", texto).strip()
    limpio = re.sub(r"\s+", "", limpio)

    m = re.fullmatch(r"(?i)G-?(\d+)", limpio)
    if m:
        return "G-" + m.group(1)

    # Cualquier otra cosa ('En tramite', 'VT-132432-C', '2023CU') se devuelve
    # como la escribieron: no sabemos reescribirla sin inventar.
    return texto


def normalizar_dni(texto):
    """'12345678z', '12.345.678-Z' -> '12345678Z'. None si no hay.

    De los 137 DNI que hay rellenos en los tableros de propietarios, 120 estan
    limpios (ocho digitos y letra) y 14 traen puntos, espacios o guiones. Se
    quitan los separadores y se pasa a mayusculas. No se valida la letra: hay
    un CIF de empresa y un NIE entre ellos, y los dos son legitimos.
    """
    texto = (texto or "").strip()
    if not texto:
        return None
    return re.sub(r"[\s.\-]", "", texto).upper()


def a_entero(texto):
    """'6', '6.0' y '' -> 6, 6, None. Los ceros se tratan como sin dato."""
    try:
        valor = int(float(str(texto).strip().replace(",", ".")))
    except (TypeError, ValueError):
        return None
    return valor if valor > 0 else None


def titular(texto):
    """'PEREZ DEL MOLINO' -> 'Perez del Molino'. Los acentos no se recuperan."""
    palabras = texto.title().split()
    return " ".join(
        p if i == 0 or p.lower() not in CONECTORES else p.lower()
        for i, p in enumerate(palabras)
    )


def nombre_externo(nombre_interno):
    """'I5509-C EL CORRILLO' -> 'El Corrillo - 5509'.

    Es la convencion real de la cuenta, comprobada sobre los 253 listings. El
    codigo anterior producia '5509 EL CORRILLO' y ademas solo reconocia los
    sufijos -G y -C, asi que los 39 listings con sufijo -P pasaban sin tocar.
    Si el nombre no sigue el patron se devuelve tal cual.
    """
    m = re.match(r"^\s*[A-Za-z](\d+[A-Za-z]?)\s*-\s*[A-Za-z]\s+(.+)$", nombre_interno or "")
    if not m:
        return (nombre_interno or "").strip()
    return "{} - {}".format(titular(m.group(2).strip()), m.group(1))


def localidad(pueblo=None, direccion=None, nombre=None):
    """Resuelve ((ciudad, cp, lat, lng), origen) o (None, None).

    Hay dos vias, y no valen lo mismo:

      'propietario' es la etiqueta 'Pueblo' del propietario enlazado. Es un
      desplegable cerrado y esta relleno en los 726 propietarios de los dos
      tableros con items, o sea al 100%, asi que es dato fiable y es la via
      que se usa casi siempre.

      'texto' es buscar el nombre de una localidad conocida dentro de la
      direccion o del nombre de la ficha. Es una suposicion: 'Villa Castillo'
      podria ser el nombre del chalet y no el pueblo de Castillo. Solo acierta
      en un tercio de las fichas, porque las direcciones son a nivel de calle.

    Por eso se devuelve tambien el origen: quien llame decide si avisar de que
    hay que verificarlo.
    """
    if pueblo:
        clave = normalizar(pueblo)
        clave = ALIAS_LOCALIDAD.get(clave, clave)
        if clave in LOCALIDADES:
            return LOCALIDADES[clave], "propietario"

    texto = normalizar("{} {}".format(direccion or "", nombre or ""))
    if texto:
        # De mas larga a mas corta para que 'san miguel de meruelo' gane a 'meruelo'.
        for clave in sorted(LOCALIDADES, key=len, reverse=True):
            if re.search(r"\b{}\b".format(re.escape(clave)), texto):
                return LOCALIDADES[clave], "texto"

    return None, None


def _amenidades_de_lista(texto, tabla):
    """Traduce un dropdown de Monday ('Horno, Lavadora') a ids de Hostaway."""
    ids = []
    for parte in (texto or "").split(","):
        ids.extend(tabla.get(normalizar(parte), []))
    return ids


def amenidades(ficha):
    """Ids de amenidades deducidos de la ficha, sin repetidos y en orden.

    Las casillas de Monday solo distinguen 'marcada' de 'no marcada': no hay
    forma de saber si un ascensor sin marcar es que no lo hay o que nadie lo
    contesto. Por eso solo se anaden amenidades, nunca se niegan.
    """
    ids = []
    if ficha.get("wifi"):
        ids += AMENIDAD_WIFI
    if ficha.get("ascensor"):
        ids += AMENIDAD_ASCENSOR
    if ficha.get("calefaccion"):
        ids += AMENIDAD_CALEFACCION

    cocina = _amenidades_de_lista(ficha.get("cocina"), EQUIPAMIENTO_COCINA)
    if cocina:
        ids += AMENIDAD_COCINA + cocina

    ids += _amenidades_de_lista(ficha.get("garaje"), GARAJE)
    ids += _amenidades_de_lista(ficha.get("exterior"), EXTERIOR)

    vistos = []
    for i in ids:
        if i not in vistos:
            vistos.append(i)
    return vistos


def construir_payload(ficha):
    """Devuelve (payload para POST /v1/listings, lista de avisos).

    Los avisos son los campos que no se han podido rellenar con datos reales.
    Se anaden al principio de la descripcion para que quien revise el listing
    en Hostaway vea exactamente que le falta.
    """
    avisos = []

    nombre = (ficha.get("nombre") or "").strip()
    direccion = (ficha.get("direccion") or "").strip()

    tipo = TIPO_VIVIENDA.get(normalizar(ficha.get("tipo_vivienda")))
    if tipo is None:
        tipo = TIPO_VIVIENDA_POR_DEFECTO
        avisos.append("Tipo de vivienda sin definir en Monday: se ha puesto Apartamento")

    payload = {
        "propertyTypeId": tipo,
        "name": nombre,
        "internalListingName": nombre,
        "externalListingName": nombre_externo(nombre),
        "address": direccion,
        "publicAddress": direccion,
        "country": "Spain",
        "countryCode": "ES",
        "state": "Cantabria",
        "language": "es",
        "currencyCode": "EUR",
        "timeZoneName": "Europe/Madrid",
        # Convencion de la cuenta, identica en los 253 listings existentes.
        "price": 1000,
        "instantBookable": 1,
        "allowSameDayBooking": 1,
        # 4 horas de antelacion minima. Aqui se sale a proposito de lo que tiene
        # la cuenta: los 253 listings de hoy valen 12, y los nuevos van a 4
        # porque es la antelacion que se quiere de verdad. Los viejos se quedan
        # como estan hasta que alguien decida cambiarlos en bloque.
        "sameDayBookingLeadTime": 4,
        # Horas de antelacion minima para reservar. Antes no se mandaba y los
        # listings nuevos nacian sin ella. Lo tienen 218 de los 253 y 34 de los
        # 40 mas nuevos, siempre a 4.
        "airbnbBookingLeadTime": 4,
        "cancellationPolicy": "strict",
        "minNights": 1,
        "maxNights": 1000,
        "guestsIncluded": 1,
        "cleaningFee": 0,
        "priceForExtraPerson": 0,
        "weeklyDiscount": 0.93,
        "monthlyDiscount": 0.82,
        "refundableDamageDeposit": 150,
        "isDepositStayCollected": 1,
        "checkInTimeStart": 16,
        "checkInTimeEnd": 20,
        "checkOutTime": 11,
        "roomType": "entire_home",
        "bathroomType": "private",
        "houseRules": (
            "-Horario de check in: Todos los días de 16 a 20 horas \n\n"
            "-Horario de check out: 11 de la mañana \n\n"
            "-Restricciones: No se aceptan grupos de jóvenes menores de 26 años"
        ),
        # contactName NO se fija: en Hostaway es el nombre del propietario, no
        # el de la empresa. Hay 172 nombres distintos en los 253 listings y
        # 'Apartamentos Cantabria S.L' aparece exactamente 1 vez. Se rellena
        # desde el propietario enlazado en Monday si lo hay, y si no se avisa.
        "contactSurName": "",
        "contactPhone1": "+34 942 679 435",
        "contactPhone2": None,
        "contactEmail": "reservas@apartamentoscantabria.net",
        "contactAddress": "AVENIDA JUAN HORMAECHEA 58. 39195 ISLA (CANTABRIA)",
        # airbnbPetFeeAmount ya no va aqui: se pone mas abajo segun lo que diga
        # la columna de mascotas. Antes se mandaba 35 a todos los listings, lo
        # que dejaba tarifa de mascota puesta en apartamentos que no la admiten.
        # Ajustes que son convencion de la cuenta: cada uno vale igual en 244 o
        # mas de los 253 listings. Antes se creaban sin ellos y habia que
        # ponerlos a mano listing por listing.
        "cancellationPolicyId": 254959,
        "airbnbCancellationPolicyId": 79387,
        # No se mandan bookingCancellationPolicyId (79382),
        # vrboCancellationPolicyId (79371) ni marriottCancellationPolicyId
        # (79377): el changelog de Hostaway del 05/10/2026 los declara de solo
        # lectura y el alta los ignora. Hostaway ya los pone por su cuenta, y
        # mandarlos con un valor que no convierta a su tipo devuelve un 403 que
        # tumbaria el alta entera. Comprobado en los 8 ultimos listings: los
        # traen puestos sin que los enviemos.
        "guestPerPersonPerNightTax": 0,
        "propertyRentTax": 0,
        "listingAmenities": [{"amenityId": i} for i in amenidades(ficha)],
        "listingFeeSetting": [dict(t) for t in TARIFAS_FIJAS],
        "listingBedTypes": [],
        "listingImages": [],
        "listingTags": [],
    }

    plazas = a_entero(ficha.get("plazas"))
    if plazas:
        payload["personCapacity"] = plazas
    else:
        avisos.append("Nº de plazas sin rellenar en Monday")

    dormitorios = a_entero(ficha.get("dormitorios"))
    if dormitorios:
        payload["bedroomsNumber"] = dormitorios
    else:
        avisos.append("Nº de dormitorios sin rellenar en Monday")

    banos = a_entero(ficha.get("banos"))
    if banos:
        payload["bathroomsNumber"] = banos
    else:
        avisos.append("Nº de baños sin rellenar en Monday")

    # No hay columna de camas en Monday y no se puede deducir de las plazas: en
    # los listings reales la relacion va de 3 camas/4 plazas a 6/7. Se deja sin
    # poner antes que inventarlo.
    avisos.append("Nº de camas: no existe ese dato en Monday, hay que ponerlo a mano")

    propietario = (ficha.get("propietario") or "").strip()
    if propietario:
        # En Monday la relacion admite varios; para el contacto se usa el primero.
        payload["contactName"] = propietario.split(",")[0].strip()
    else:
        avisos.append(
            "Contacto del propietario sin rellenar: la ficha no tiene enlazado "
            "su PROPIETARIO en Monday"
        )

    # DNI del propietario -> contactSurName.
    #
    # Esto es a proposito y no es un error: la API v1 no tiene taxId. Se
    # comprobaron los 152 campos del listing (en /listings y en /listings/{id},
    # identicos), los 138 de la reserva, listingSettings (None en los 251),
    # /propertyOwners, /owners, /contacts, /listingOwners, /billingDetails,
    # /taxes y /guestInvoicing (404 todos), y no existe en ninguna parte. El
    # apellido del contacto es el hueco que queda, y no se pierde nada: lo
    # tienen 8 de los 251 listings, porque el nombre completo va entero en
    # contactName en los otros 243. Tampoco sale en los canales.
    #
    # Si algun dia Hostaway expone el taxId, esto es una linea: cambiar la
    # clave y quitar este comentario.
    if ficha.get("dni"):
        payload["contactSurName"] = ficha["dni"]
    elif propietario:
        avisos.append(
            "DNI del propietario sin rellenar en Monday: solo lo tienen 137 de "
            "los 726 propietarios. Va en el apellido del contacto"
        )

    sitio, origen = localidad(ficha.get("pueblo"), direccion, nombre)
    if sitio:
        ciudad, cp, lat, lng = sitio
        payload["city"] = ciudad
        payload["zipcode"] = cp
        payload["lat"] = lat
        payload["lng"] = lng

        oficina = OFICINA_POR_LOCALIDAD.get(normalizar(ciudad), OFICINA_POR_DEFECTO)
        payload["customFieldValues"] = [
            {"customFieldId": CAMPO_DIRECCION_OFICINA, "value": oficina["direccion"]},
            {"customFieldId": CAMPO_MAPS_OFICINA, "value": oficina["maps"]},
        ]
        # Se anade, no se asigna: la etiqueta de mascota puede estar ya puesta.
        payload["listingTags"].append({"id": oficina["tag"]})

        if origen == "texto":
            avisos.append(
                "Localidad ({}) deducida del texto de la ficha, no del propietario: "
                "verificar el pueblo y las coordenadas".format(ciudad)
            )
    else:
        avisos.append(
            "Localidad no identificada: faltan ciudad, código postal, coordenadas "
            "y oficina asignada. Se resuelve solo si la ficha tiene enlazado su "
            "PROPIETARIO en Monday"
        )

    # El 'Link Google Maps Apartamento' (campo 57873) lo tienen 252 de 253
    # listings, pero es un enlace al portal concreto. Con las coordenadas que
    # tenemos, que son el centro del pueblo, saldria un enlace que apunta a otro
    # sitio, asi que se deja vacio.
    avisos.append("Link Google Maps del apartamento: hay que ponerlo a mano")

    # La serie de facturacion no se puede deducir. Esta puesta en los 253
    # listings ('Rocio' en 171, 'Alojamientos' en 81) pero no la determina ni el
    # pueblo, ni la oficina, ni el propietario: hay propietarios con listings en
    # las dos series. Es una decision de negocio. Importa porque la funcion de
    # facturacion la lee para elegir serie e IVA.
    avisos.append(
        "Serie de facturación (Rocío / Alojamientos): hay que elegirla a mano, "
        "y con ella las etiquetas correspondientes"
    )

    # Licencia turistica. Hostaway tiene cuatro campos escribibles, y de Monday
    # salen dos: el numero (columna "Licencia turística") y el tipo VUT/ATH
    # ("Tipo de licencia"). Las fechas no tienen columna, asi que se avisa.
    licencia = normalizar_licencia(ficha.get("licencia"))
    if licencia and not re.search(r"\d{3}", licencia):
        # 'En tramite' y similares NO se mandan. Hostaway tiene hoy dos
        # listings con 'En tramite' y uno con '2023CU' metidos en este campo, y
        # es lo que lo vuelve inservible para cruzar o buscar. Mejor vacio y
        # con aviso que ocupado con un texto que no es una licencia.
        avisos.append(
            "La ficha pone '{}' en la licencia, que no es un número: se deja "
            "vacía en Hostaway y hay que ponerla a mano".format(licencia)
        )
        licencia = None

    if licencia:
        payload["propertyLicenseNumber"] = licencia

        tipo = TIPO_LICENCIA.get(normalizar(ficha.get("tipo_licencia")))
        if tipo:
            payload["propertyLicenseType"] = tipo
        else:
            # Hoy el tipo esta puesto en 6 de las 276 fichas, los mismos 6 que
            # lo tienen en Hostaway. Es el dato que mas falta, no el numero.
            avisos.append(
                "Tipo de licencia (VUT / ATH) sin marcar en la ficha: hay que "
                "ponerlo a mano en Hostaway"
            )

        # propertyLicenseIssueDate lo tienen 129 de los 251 listings, en
        # formato YYYY-MM-DD. propertyLicenseExpirationDate no lo tiene
        # ninguno, asi que de la caducidad no se avisa: nadie la usa.
        avisos.append(
            "Fecha de emisión de la licencia: hay que ponerla a mano "
            "(YYYY-MM-DD). No hay columna para ella en Monday"
        )

        if licencia != (ficha.get("licencia") or "").strip():
            avisos.append(
                "El número de licencia se ha normalizado a '{}' (en la ficha "
                "estaba como '{}')".format(licencia, (ficha.get("licencia") or "").strip())
            )
        if not re.fullmatch(r"G-\d+", licencia):
            avisos.append(
                "El número de licencia '{}' no tiene la forma G-dígitos: "
                "comprobarlo antes de darlo por bueno".format(licencia)
            )
    elif not (ficha.get("licencia") or "").strip():
        # 182 de las 276 fichas no la tienen puesta. Si la ficha SI traia algo
        # pero no era un numero, ya se ha avisado arriba y no se repite.
        avisos.append(
            "Licencia turística sin rellenar en la ficha: hay que poner número, "
            "tipo y fecha de emisión a mano en Hostaway"
        )

    # Mascotas. En Hostaway son cinco cosas distintas y tienen que ir juntas o
    # el listing queda incoherente: la etiqueta 'pet' (74985), el amenity 37
    # 'Pets allowed', maxPetsAllowed, el petFee del listing y
    # airbnbPetFeeAmount. De esas cinco, por API solo se pueden escribir
    # maxPetsAllowed y airbnbPetFeeAmount: listingTags y listingFeeSetting se
    # ignoran en el PUT (200 y no guardan), y listingAmenities se escribe pero
    # REEMPLAZA la lista entera, asi que no se toca desde aqui. Lo que no se
    # puede mandar se avisa.
    admite, origen = decidir_mascotas(ficha)
    if admite:
        payload["listingTags"].append({"id": ETIQUETA_MASCOTA})
        payload["maxPetsAllowed"] = MAX_MASCOTAS
        payload["airbnbPetFeeAmount"] = TARIFA_MASCOTA
        avisos.append(
            "Admite mascotas: puestos el máximo de 1 y la tarifa de Airbnb "
            "({} €). Falta a mano el fee 'Mascota' del listing ({} €, flat, por "
            "reserva, no obligatorio) y el amenity 'Pets allowed': la API no "
            "deja escribir ninguno de los dos".format(TARIFA_MASCOTA, TARIFA_MASCOTA)
        )
    elif admite is False:
        # Sin tarifa en vez de 0: es como estan los 93 listings que no admiten.
        avisos.append(
            "No admite mascotas: no se manda tarifa ni máximo. Comprobar que no "
            "le queda el amenity 'Pets allowed' ni el fee 'Mascota'"
        )
    else:
        avisos.append(
            "Mascotas sin confirmar: la columna 'Mascotas' de la ficha está "
            "vacía y la nota no lo aclara. Si el propietario acepta, hay que "
            "poner etiqueta, amenity, máximo, fee del listing y tarifa de Airbnb"
        )

    if admite is not None and origen == "nota":
        avisos.append(
            "La política de mascotas se ha deducido de la nota de texto, no de "
            "la columna 'Mascotas', que está vacía: verificarla"
        )

    # Los cinco markups de canal (airbnbOfficialListingMarkup,
    # homeawayApiMarkup, bookingEngineMarkup, marriottListingMarkup,
    # partnersListingMarkup) tampoco se mandan: misma entrada del changelog del
    # 05/10/2026, el alta los ignora. Hostaway aplica 1.17 en Airbnb y 1.15 en
    # Homeaway por su cuenta. Si alguno sale desviado, como I2034 La Coqueta con
    # 1.15 en Airbnb, hay que corregirlo a mano en Hostaway.

    habitacion = HABITACION_BOOKINGCOM.get(payload["propertyTypeId"])
    if habitacion:
        payload["bookingcomPropertyRoomName"] = habitacion
    else:
        avisos.append(
            "Nombre de habitación de Booking.com: hay que ponerlo a mano "
            "(en casas y adosados no hay un valor estándar)"
        )

    # Los nombres comerciales de cada canal (bookingcomPropertyName, airbnbName,
    # homeawayPropertyName) no se deducen: son texto de marketing distinto del
    # nombre del listing. Solo 31 de 253 coinciden con externalListingName.
    avisos.append(
        "Nombres comerciales de Airbnb, Booking.com y Vrbo: hay que escribirlos"
    )

    # El recargo de Booking.com se configura por apartamento en la interfaz de
    # Hostaway, pero su API no lo expone: no esta entre los 145 campos del
    # listing, ni aparece con ningun flag de include, ni hay endpoint que lo
    # sirva. Los unicos markup que se pueden escribir son los cinco de arriba.
    # Como ese canal es el que mas reservas trae, conviene que quien revise el
    # listing lo ponga a mano y no lo descubra tarde.
    avisos.append(
        "Recargo de Booking.com: ponerlo a mano en Hostaway, la API no permite escribirlo"
    )

    # Con la antelacion minima queda una duda. Los dos campos que se mandan
    # (sameDayBookingLeadTime y airbnbBookingLeadTime) van a 4 y los dos se
    # escriben bien, pero ninguno lleva el nombre de Booking.com y la API no
    # expone nada por canal: no hay endpoint de planes de tarifas, que es donde
    # ese ajuste vive en la interfaz. Asi que se avisa hasta comprobarlo en una
    # pantalla, y entonces este aviso se cae.
    avisos.append(
        "Antelación mínima de Booking.com: comprobar que son 4 horas. Se manda 4 "
        "por API, pero no está confirmado que ese campo sea el de ese canal"
    )

    payload["description"] = "OJO! PENDIENTE\n\n" + "\n".join(
        "- " + a for a in avisos
    ) + (
        "\n\nServicios incluidos (Máximo 1 cambio):\n"
        "- Toallas: cambio tras 4 días.\n"
        "- Ropa de cama: cambio tras 7 días.\n\n"
        "Servicios opcionales:\n"
        "- Cuna: sujeta a suplemento"
    )
    payload["specialInstruction"] = "OJO! PENDIENTE"
    payload["doorSecurityCode"] = ""

    return payload, avisos
