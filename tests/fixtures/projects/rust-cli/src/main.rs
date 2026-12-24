fn forecast(city: &str) -> Result<String, String> {
    let city = city.trim();
    if city.is_empty() {
        return Err("city is required".to_string());
    }
    Ok(format!("{city}: 21"))
}

fn main() {
    match forecast(&std::env::args().nth(1).unwrap_or_default()) {
        Ok(line) => println!("{line}"),
        Err(error) => {
            eprintln!("{error}");
            std::process::exit(2);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::forecast;

    #[test]
    fn known_city() {
        assert_eq!(forecast("Moscow").unwrap(), "Moscow: 21");
    }

    #[test]
    fn empty_city() {
        assert!(forecast(" ").is_err());
    }
}
