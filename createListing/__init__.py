import azure.functions as func
import logging
import json
import requests
import re

MONDAY_API_URL = "https://api.monday.com/v2"
MONDAY_API_KEY = "eyJhbGciOiJIUzI1NiJ9.eyJ0aWQiOjQwNDQwNjI3MywiYWFpIjoxMSwidWlkIjo2NTMxMzU2MCwiaWFkIjoiMjAyNC0wOC0zMFQxODoyMzozMS4wMDBaIiwicGVyIjoibWU6d3JpdGUiLCJhY3RpZCI6MjUxMzkxNDksInJnbiI6ImV1YzEifQ.qyU9j29vOkMrXdb2_ymf-7rbV7yIeL17tFuMUr0yteA"
URL = "https://api.breezeway.io/"
URL_HOSTAWAY_TOKEN = "https://api.hostaway.com/v1/accessTokens"  # Define la URL para obtener el token de Hostaway
COMPANY_ID = 8172
fecha_hoy = ""
hostaway_token = "" 

def obtener_acceso_hostaway():
    global hostaway_token
    try:
        logging.info("Obteniendo token de Hostaway...")
        payload = {
            "grant_type": "client_credentials",
            "client_id": "81585",
            "client_secret": "0e3c059dceb6ec1e9ec6d5c6cf4030d9c9b6e5b83d3a70d177cf66838694db5f",
            "scope": "general"
        }
        headers = {'Content-type': "application/x-www-form-urlencoded", 'Cache-control': "no-cache"}
        response = requests.post(URL_HOSTAWAY_TOKEN, data=payload, headers=headers)
        response.raise_for_status()
        hostaway_token = response.json()["access_token"]
        logging.info("Token de Hostaway obtenido con éxito.")
    except requests.RequestException as e:
        logging.error(f"Error al obtener token de Hostaway: {str(e)}")
        raise

def crear_listing(nombreApartamento, direccion):
    external_listing_name = re.sub(r"^[A-Za-z](\d+)-[GC]\s*", r"\1 ", nombreApartamento).strip()
    logging.info(f"Creando listing con nombre: {nombreApartamento} y dirección: {direccion}")
    obtener_acceso_hostaway()
    endpoint = "https://api.hostaway.com/v1/listings"
    headers = {
        "Authorization": f"Bearer {hostaway_token}",
        "Content-Type": "application/json"
    }

    data = {
        "propertyTypeId": 2,
        "name": nombreApartamento,
        "externalListingName": external_listing_name,
        "internalListingName": nombreApartamento,
        "description": "OJO! PENDIENTE\n\nServicios incluidos (Máximo 1 cambio):\n- Toallas: cambio tras 4 días.\n- Ropa de cama: cambio tras 7 días.\n\nServicios opcionales:\n- Cuna/Cuna: sujeta a suplemento",  # ajusta si lo traes de Monday
        # Fijos según tu plantilla
        "houseRules": "-Horario de check in: Todos los días de 16 a 20 horas \n\n-Horario de check out: 11 de la mañana \n\n-Restricciones: No se aceptan grupos de jóvenes menores de 26 años",
        "specialInstruction": "OJO! PENDIENTE",
        "doorSecurityCode": "",
        "country": "Spain",
        "countryCode": "ES",
        "state": "Cantabria",
        "city": "Isla",                 #  edes sobreescribir más adelante si lo traes de Monday
        "street": "",                   # opcional: parsear de 'direccion'
        "address": direccion,
        "publicAddress": direccion,
        "zipcode": "39195",

        "price": 1000,                  # default; cámbialo si lo lees de Monday

        "weeklyDiscount": 0.93,
        "monthlyDiscount": 0.82,
        "refundableDamageDeposit": 150,
        "isDepositStayCollected": 1,
        # Defaults operativos (puedes moverlos a overrides más adelante)
        "personCapacity": 5,
        "lat": 43.4957211,
        "lng": -3.5484009,
        "checkInTimeStart": 16,
        "checkInTimeEnd": 20,
        "checkOutTime": 11,
        "cancellationPolicy": "strict",
        "squareMeters": 70,
        "roomType": "entire_home",
        "bathroomType": "private",
        "bedroomsNumber": 2,
        "bedsNumber": 4,
        "bathroomsNumber": 2,
        "minNights": 1,
        "maxNights": 1000,
        "guestsIncluded": 1,
        "cleaningFee": 0,
        "priceForExtraPerson": 0,
        "instantBookable": 1,
        "allowSameDayBooking": 1,
        "sameDayBookingLeadTime": 12,
        # Textos canal (los dejo fuera; añade si los tienes)
        # "airbnbName": "",
        # "airbnbSummary": "",
        # "airbnbSpace": "",
        # Contacto (fijo según tu listing)
        "contactName": "Apartamentos Cantabria S.L",
        "contactSurName": "",
        "contactPhone1": "+34 942 679 435",
        "contactPhone2": None,
        "contactLanguage": "Spanish",
        "contactEmail": "reservas@apartamentoscantabria.net",
        "contactAddress": "AVENIDA JUAN HORMAECHEA 58. 39195 ISLA (CANTABRIA)",
        "language": "es",
        "currencyCode": "EUR",
        "timeZoneName": "Europe/Madrid",
        "wifiUsername": None,
        "wifiPassword": None,
        "propertyLicenseNumber": None,
        "propertyLicenseIssueDate": None,
        "airbnbPetFeeAmount": 35,
        "listingAmenities": [],
        "listingBedTypes": [],
        "listingImages": [],
        "listingTags": []
    }

    try:
        response = requests.post(endpoint, headers=headers, data=json.dumps(data))
        logging.info(f"Respuesta Hostaway status: {response.status_code}")
        if response.status_code == 201:
            logging.info("Listing creado exitosamente.")
            return response.json()
        else:
            logging.error(f"Error al crear listing: {response.status_code} - {response.text}")
            return {"error": response.text}
    except Exception as e:
        logging.error(f"Excepción al llamar a Hostaway: {str(e)}")
        return {"error": "Fallo en la llamada a Hostaway"}

def main(req: func.HttpRequest) -> func.HttpResponse:
    logging.info('Inicio de ejecución de función HTTP.')

    try:
        req_body = req.get_json(    )
        logging.info("JSON recibido correctamente.")
    except Exception as e:
        logging.error("Error al parsear JSON de entrada.")
        return func.HttpResponse("Body inválido", status_code=400)

    if "challenge" in req_body:
        logging.info("Challenge recibido desde webhook, devolviendo challenge.")
        return func.HttpResponse(json.dumps(req_body), mimetype="application/json")

    try:
        pulse_id = int(req_body["event"]["pulseId"])
        logging.info(f"pulseId recibido: {pulse_id}")
    except (KeyError, ValueError):
        logging.error("pulseId inválido o ausente.")
        return func.HttpResponse("pulseId inválido", status_code=400)

    headers = {
        "Authorization": MONDAY_API_KEY,
        "Content-Type": "application/json"
    }

    query = {
        "query": """
            query ($itemId: [ID!]) {
                items(ids: $itemId) {
                    name
                    column_values {
                        id
                        text
                        column {
                            id
                            title
                        }
                        value
                    }
                }
            }
        """,
        "variables": {
            "itemId": pulse_id
        }
    }

    try:
        logging.info("Lanzando query a Monday...")
        response = requests.post(MONDAY_API_URL, json=query, headers=headers)
        response.raise_for_status()
        data = response.json()
        logging.info("Respuesta de Monday recibida correctamente.")

        column_values = data["data"]["items"][0]["column_values"]

        nombre = None
        direccion = None

        for col in column_values:
            title = col.get("column", {}).get("title", "").strip().lower()
            if title == "nombre del apartamento":
                nombre = col.get("text", "").strip()
            elif title == "direccion exacta":
                direccion = col.get("text", "").strip()

        logging.info(f"Nombre: {nombre}, Dirección: {direccion}")

        if not nombre or not direccion:
            logging.warning("Faltan nombre o dirección en el item.")
            return func.HttpResponse("Faltan nombre o dirección", status_code=400)

        resultado = crear_listing(nombre, direccion)
        logging.info("Proceso completo, devolviendo resultado.")
        return func.HttpResponse(json.dumps(resultado), mimetype="application/json", status_code=200)

    except Exception as e:
        logging.error(f"Error procesando la función: {e}")
        return func.HttpResponse("Error interno", status_code=500)