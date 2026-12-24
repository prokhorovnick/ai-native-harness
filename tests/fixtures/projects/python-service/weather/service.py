def forecast(city: str) -> dict:
    if not city or not city.strip():
        raise ValueError("city is required")
    return {"city": city.strip(), "temperature": 21}
