#pragma once
#include <string>
struct Forecast { std::string city; int temperature; };
Forecast forecast(const std::string& city);
