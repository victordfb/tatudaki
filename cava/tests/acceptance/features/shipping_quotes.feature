Feature: Shipping quotes from the site calculators for the workshop CEP

  Scenario: A real quote is preferred to the rule
    Given products "Ryzen 5 7600"
    And the workshop CEP is "70000-001"
    And shipping costs 39.90 at Kabum, free from 300.00
    When the sources are collected on 2026-12-21 09:00 and show
      | source | shows        | card  |
      | Kabum  | Ryzen 5 7600 | 90.00 |
    And Kabum quoted 0.00 with 4 business days for 3 "Ryzen 5 7600" to "70000-001" on 2026-12-21 08:00
    And a plan is made on 2026-12-21 10:00 for 3 "Ryzen 5 7600"
    Then the Kabum order has shipping 0.00 with basis "quote"
    And the Kabum calculator was not asked

  Scenario: Without the quote the rule would charge the fee
    Given products "Ryzen 5 7600"
    And the workshop CEP is "70000-001"
    And shipping costs 39.90 at Kabum, free from 300.00
    When the sources are collected on 2026-12-21 09:00 and show
      | source | shows        | card  |
      | Kabum  | Ryzen 5 7600 | 90.00 |
    And a plan is made on 2026-12-21 10:00 for 3 "Ryzen 5 7600"
    Then the Kabum order has shipping 39.90 with basis "rule"

  Scenario: A quote older than 24 hours is not used
    Given products "Ryzen 5 7600"
    And the workshop CEP is "70000-001"
    And shipping costs 39.90 at Kabum, free from 300.00
    When the sources are collected on 2026-12-21 09:00 and show
      | source | shows        | card  |
      | Kabum  | Ryzen 5 7600 | 90.00 |
    And Kabum quoted 0.00 with 4 business days for 3 "Ryzen 5 7600" to "70000-001" on 2026-12-20 09:00
    And a plan is made on 2026-12-21 10:00 for 3 "Ryzen 5 7600"
    Then the Kabum order has shipping 39.90 with basis "rule"
    And the Kabum calculator was asked 1 time

  Scenario: A quote from exactly 24 hours ago is still used
    Given products "Ryzen 5 7600"
    And the workshop CEP is "70000-001"
    And shipping costs 39.90 at Kabum, free from 300.00
    When the sources are collected on 2026-12-21 09:00 and show
      | source | shows        | card  |
      | Kabum  | Ryzen 5 7600 | 90.00 |
    And Kabum quoted 0.00 with 4 business days for 3 "Ryzen 5 7600" to "70000-001" on 2026-12-20 10:00
    And a plan is made on 2026-12-21 10:00 for 3 "Ryzen 5 7600"
    Then the Kabum order has shipping 0.00 with basis "quote"
    And the Kabum calculator was not asked

  Scenario: A quote for another CEP is not used
    Given products "Ryzen 5 7600"
    And the workshop CEP is "70000-001"
    And shipping costs 39.90 at Kabum, free from 300.00
    When the sources are collected on 2026-12-21 09:00 and show
      | source | shows        | card  |
      | Kabum  | Ryzen 5 7600 | 90.00 |
    And Kabum quoted 0.00 with 4 business days for 3 "Ryzen 5 7600" to "70000-001" on 2026-12-21 08:00
    And the workshop CEP is changed to "70100-000"
    And a plan is made on 2026-12-21 10:00 for 3 "Ryzen 5 7600"
    Then the Kabum order has shipping 39.90 with basis "rule"
    And the Kabum calculator was asked 1 time for the CEP "70100-000"

  Scenario: A quote for another CEP is replaced by the calculator's answer
    Given products "Ryzen 5 7600"
    And the workshop CEP is "70000-001"
    And shipping costs 39.90 at Kabum, free from 300.00
    When the sources are collected on 2026-12-21 09:00 and show
      | source | shows        | card  |
      | Kabum  | Ryzen 5 7600 | 90.00 |
    And Kabum quoted 0.00 with 4 business days for 3 "Ryzen 5 7600" to "70000-001" on 2026-12-21 08:00
    And the workshop CEP is changed to "70100-000"
    And the Kabum calculator answers 15.00 with 2 business days for 3 "Ryzen 5 7600"
    And a plan is made on 2026-12-21 10:00 for 3 "Ryzen 5 7600"
    Then the Kabum order has shipping 15.00 with basis "quote"

  Scenario: A dearer quote makes the plan solve again and keep the source
    Given products "Ryzen 5 7600"
    And the workshop CEP is "70000-001"
    And shipping costs 29.90 at Pichau
    When the sources are collected on 2026-12-21 09:00 and show
      | source | shows        | card    |
      | Pichau | Ryzen 5 7600 | 1000.00 |
    And the Pichau calculator answers 60.00 with 3 business days for 3 "Ryzen 5 7600"
    And a plan is made on 2026-12-21 10:00 for 3 "Ryzen 5 7600"
    Then the plan buys
      | order  | item         | units | price   | shipping |
      | Pichau | Ryzen 5 7600 | 3     | 1000.00 | 60.00    |
    And the Pichau order has shipping 60.00 with basis "quote"
    And the Pichau calculator was asked 1 time

  Scenario: A dearer quote makes the plan solve again and leave the source
    Given products "Ryzen 5 7600"
    And the workshop CEP is "70000-001"
    And shipping costs 29.90 at Pichau
    And shipping costs 0.00 at Kabum
    When the sources are collected on 2026-12-21 09:00 and show
      | source | shows        | card    |
      | Pichau | Ryzen 5 7600 | 1000.00 |
      | Kabum  | Ryzen 5 7600 | 1010.00 |
    And the Pichau calculator answers 60.00 with 3 business days for 3 "Ryzen 5 7600"
    And a plan is made on 2026-12-21 10:00 for 3 "Ryzen 5 7600"
    Then the plan buys
      | order | item         | units | price   | shipping |
      | Kabum | Ryzen 5 7600 | 3     | 1010.00 | 0.00     |
    And the Pichau calculator was asked 1 time

  Scenario: A failing calculator keeps the rule
    Given products "Ryzen 5 7600"
    And the workshop CEP is "70000-001"
    And shipping costs 29.90 at Pichau
    When the sources are collected on 2026-12-21 09:00 and show
      | source | shows        | card    |
      | Pichau | Ryzen 5 7600 | 1000.00 |
    And the Pichau calculator fails as "human_check" for 3 "Ryzen 5 7600"
    And a plan is made on 2026-12-21 10:00 for 3 "Ryzen 5 7600"
    Then the plan is complete
    And the Pichau order has shipping 29.90 with basis "rule"
    And the Pichau calculator was asked 1 time

  Scenario: A source that does not deliver keeps the rule
    Given products "Ryzen 5 7600"
    And the workshop CEP is "70000-001"
    And shipping costs 29.90 at Pichau
    When the sources are collected on 2026-12-21 09:00 and show
      | source | shows        | card    |
      | Pichau | Ryzen 5 7600 | 1000.00 |
    And a plan is made on 2026-12-21 10:00 for 3 "Ryzen 5 7600"
    Then the Pichau order has shipping 29.90 with basis "rule"

  Scenario: A quote with delivery days makes the arrival exact
    Given products "Ryzen 5 7600"
    And the workshop CEP is "70000-001"
    And shipping costs 29.90 at Pichau
    And Pichau estimates shipping at 45.00 with 1 business days of handling and 5 of shipping
    When the sources are collected on 2026-12-21 09:00 and show
      | source | shows        | card    |
      | Pichau | Ryzen 5 7600 | 1000.00 |
    And the Pichau calculator answers 60.00 with 3 business days for 1 "Ryzen 5 7600"
    And a plan is made on 2026-12-21 10:00 for 1 "Ryzen 5 7600"
    Then the expected arrival of "Ryzen 5 7600" is 2026-12-28, marked as quoted
