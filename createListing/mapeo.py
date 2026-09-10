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

GARAJE = {
    "privado": [111, 314],                          # Garage, Private parking
    "plaza parking privada exterior": [314],        # Private parking
    "comunitario": [111],                           # Garage
    "parking comunitario": [111],
    "campa": [39],                                  # Free parking
    "parking en exterior": [39],
    "no": [],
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
    "propietario": "board_relation_mkv3wjxp",
    # "Se ha hablado de perro? Cantidad a declarar? Alguna nota adicional"
    "mascotas": "texto_largo__1",
}

# Columna "Pueblo" en los tableros de propietarios.
COL_PUEBLO_PROPIETARIO = "label__1"

# --- Mascotas --------------------------------------------------------------
# Los apartamentos que admiten perro se filtran por la etiqueta 'pet', que hoy
# llevan 151 de los 253 listings.
ETIQUETA_MASCOTA = 74985
MAX_MASCOTAS = 1   # los 20 listings que tienen el campo puesto valen todos 1

# En Monday no hay casilla de mascotas: el dato esta dentro de la columna de
# texto libre "Se ha hablado de perro?...", rellena en 60 de las 118 fichas.
# Las respuestas repiten unas pocas formas ("Perros si", "Mascotas no",
# "acepta mascota"), asi que se leen con patrones y lo que no encaje se deja sin
# decidir en vez de suponer.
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
# No son fijos para siempre: el de Airbnb paso de 1.16 a 1.17 a mitad de 2025
# (1.16 hasta mayo, transicion en junio y julio, y 1.17 en los 56 listings
# creados en 2026 sin una sola excepcion). Por eso no se dejan a fuego: se leen
# de los listings dados de alta mas recientemente, y estos valores solo son el
# respaldo si esa lectura no diera nada.
MARKUPS_POR_DEFECTO = {
    "airbnbOfficialListingMarkup": 1.17,
    "homeawayApiMarkup": 1.15,
    "bookingEngineMarkup": 1,
    "marriottListingMarkup": 1,
    "partnersListingMarkup": 1,
}
LISTINGS_PARA_MARKUPS = 30


def markups(listings=None):
    """Recargos de canal tomados de los listings mas nuevos.

    Se coge el valor mas repetido entre los ultimos dados de alta, no el del
    ultimo a secas: un solo listing puede ser una excepcion, como el Quinfer que
    tiene el recargo de Vrbo a 1 porque las habitaciones de hotel no van a ese
    canal.
    """
    if not listings:
        return dict(MARKUPS_POR_DEFECTO)

    recientes = sorted(
        (l for l in listings if l.get("insertedOn")),
        key=lambda l: l["insertedOn"], reverse=True,
    )[:LISTINGS_PARA_MARKUPS]

    resultado = dict(MARKUPS_POR_DEFECTO)
    for campo in MARKUPS_POR_DEFECTO:
        valores = [l.get(campo) for l in recientes if l.get(campo) is not None]
        if valores:
            resultado[campo] = max(set(valores), key=valores.count)
    return resultado


def normalizar(texto):
    """Minusculas, sin acentos y sin puntuacion, para comparar."""
    texto = unicodedata.normalize("NFD", texto or "")
    texto = texto.encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-zA-Z0-9]+", " ", texto).lower().split())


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
      desplegable cerrado y esta relleno en los 407 propietarios, asi que es
      dato fiable.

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

    vistos = []
    for i in ids:
        if i not in vistos:
            vistos.append(i)
    return vistos


def construir_payload(ficha, listings=None):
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
        "airbnbPetFeeAmount": 35,
        # Ajustes que son convencion de la cuenta: cada uno vale igual en 244 o
        # mas de los 253 listings. Antes se creaban sin ellos y habia que
        # ponerlos a mano listing por listing.
        "cancellationPolicyId": 254959,
        "airbnbCancellationPolicyId": 79387,
        "bookingCancellationPolicyId": 79382,
        "vrboCancellationPolicyId": 79371,
        "marriottCancellationPolicyId": 79377,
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

    # Mascotas. De las 60 fichas con la nota rellena se entienden 45; las otras
    # 15 hablan de otras cosas o se contradicen ('No perros, pero si sale alguna
    # reserva se hacen excepciones'), y esas se dejan para que las mire alguien.
    admite = acepta_mascotas(ficha.get("mascotas"))
    if admite:
        payload["listingTags"].append({"id": ETIQUETA_MASCOTA})
        payload["maxPetsAllowed"] = MAX_MASCOTAS
        avisos.append(
            "Admite mascotas según la ficha: puestas la etiqueta 'pet' y el "
            "máximo de 1. Confirmar la tarifa de mascota (35 €)"
        )
    elif admite is False:
        # La tarifa de Airbnb se manda a 35 en todos los listings, que es como
        # estan los 152 que la tienen. Si la ficha dice que no hay perro, sobra.
        avisos.append(
            "La ficha dice que NO admite mascotas: quitar la tarifa de mascota "
            "de Airbnb (35 €), que se pone por defecto"
        )
    else:
        avisos.append(
            "Mascotas: la nota de la ficha no lo aclara. Si el propietario "
            "acepta, poner la etiqueta 'pet', el máximo de mascotas y la tarifa"
        )

    payload.update(markups(listings))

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
