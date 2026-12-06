"""Сервис курсов валют (внешняя сущность из ЛР 5–6)."""
import json
import urllib.request

CBR_URL = "https://www.cbr-xml-daily.ru/daily_json.js"


def parse_cbr(payload):
    """Из ответа ЦБ получает {'USD': рублей за 1 USD, 'EUR': ...}."""
    result = {}
    for code in ("USD", "EUR"):
        item = payload["Valute"][code]
        result[code] = round(float(item["Value"]) / float(item.get("Nominal", 1)), 4)
    return result


def fetch_rates(timeout=5):
    """Скачивает курсы; при сбое сети бросает исключение (его ловит services)."""
    with urllib.request.urlopen(CBR_URL, timeout=timeout) as response:
        return parse_cbr(json.loads(response.read().decode("utf-8")))
