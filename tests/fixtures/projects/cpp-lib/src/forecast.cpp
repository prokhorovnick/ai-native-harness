#include "forecast.hpp"
#include <stdexcept>
Forecast forecast(const std::string& city) {
  if (city.empty()) throw std::invalid_argument("city is required");
  return Forecast{city, 21};
}
