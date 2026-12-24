export function forecast(city) {
  if (!city || !city.trim()) throw new Error("city is required");
  return { city: city.trim(), temperature: 21 };
}
