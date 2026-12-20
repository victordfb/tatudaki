Feature: Money is exact decimal BRL

  Scenario: Parse a pt-BR price
    When "R$ 4.299,90" is parsed
    Then the result is Ok(4299.90 BRL)

  Scenario Outline: Invalid prices
    When "<text>" is parsed
    Then the result is Err(ParseError)

    Examples:
      | text    |
      | R$ 0,00 |
      | grátis  |
      | -10,00  |

  Scenario: Half-up rounding
    Then 125.905 rounds to 125.91 and 125.904 to 125.90
