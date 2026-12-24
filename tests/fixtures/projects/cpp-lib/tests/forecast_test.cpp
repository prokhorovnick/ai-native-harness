#include "forecast.hpp"
#include <cassert>
int main() {
  assert(forecast("Moscow").city == "Moscow");
  bool thrown = false;
  try { forecast(""); } catch (const std::invalid_argument&) { thrown = true; }
  assert(thrown);
  return 0;
}
