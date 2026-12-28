Feature: Text matching, review queue and remembered decisions

  Scenario: Number tokens must match
    Given product "P1" is "WD Black SN770 1TB"
    And MLB123 is shown as "WD Black SN770 2TB NVMe"
    When the listings are collected and identified
    Then MLB123 is "doubtful" and has no product
    And the queue asks about MLB123 with the candidates "P1 by TEXT"

  Scenario: Contradicting codes
    Given product "P1" is "Ryzen 5 7600" with EAN "0730143314442"
    And product "P2" is "Ryzen 7 7700" with brand "AMD" and MPN "100-1"
    And MLB123 is shown as "Processador" with EAN "0730143314442", brand "AMD" and MPN "100-1"
    When the listings are collected and identified
    Then MLB123 is "conflict" and has no product
    And the queue asks about MLB123 with the candidates "P1 by EAN, P2 by MPN"
    When a plan is made for "P1"
    Then the plan buys nothing and shows 1 listing awaiting review

  Scenario: The decision is remembered
    Given product "P1" is "WD Black SN770 1TB"
    And MLB123 is shown as "WD Black SN770 2TB NVMe"
    When the listings are collected and identified
    And a person answers "same" as "P1" about MLB123
    Then MLB123 is linked to "P1" with basis "ANSWER"
    And the queue is empty
    When the listings are collected and identified
    Then MLB123 is linked to "P1" with basis "ANSWER"
    And the queue is empty
    When the app is closed and opened again
    And the listings are collected and identified
    Then MLB123 is linked to "P1" with basis "ANSWER"
    And the queue is empty

  Scenario: The codes change, so Cava asks again
    Given product "P1" is "WD Black SN770 1TB"
    And product "P2" is "Cooler Azul" with EAN "4006381333931"
    And MLB123 is shown as "WD Black SN770 2TB NVMe"
    When the listings are collected and identified
    And a person answers "same" as "P1" about MLB123
    And MLB123 is shown as "WD Black SN770 2TB NVMe" with EAN "4006381333931"
    And the listings are collected and identified
    Then MLB123 is "doubtful" and has no product
    And the queue asks about MLB123 with the candidates "P1 by ANSWER, P2 by EAN"

  Scenario: The answer "different"
    Given product "P1" is "WD Black SN770 1TB"
    And MLB123 is shown as "WD Black SN770 2TB NVMe" with EAN "4006381333931"
    When the listings are collected and identified
    And a person answers "different" about MLB123
    Then MLB123 is "unmatched" and has no product
    When the listings are collected and identified
    Then MLB123 is "unmatched" and has no product
    And the queue is empty
    When product "P2" is "SSD" with EAN "4006381333931"
    And the listings are collected and identified
    Then MLB123 is linked to "P2" with basis "EAN"

  Scenario: The answer "new"
    Given product "P1" is "WD Black SN770 1TB"
    And MLB123 is shown as "WD Black SN770 2TB NVMe" with EAN "4006381333931"
    And MLB456 is shown as "SSD em promoção" with EAN "4006381333931"
    When the listings are collected and identified
    Then MLB456 is "unmatched" and has no product
    When a person answers "new" about MLB123
    Then MLB123 is linked to a new product called "WD Black SN770 2TB NVMe" with basis "ANSWER"
    When the listings are collected and identified
    Then MLB456 is linked to a new product called "WD Black SN770 2TB NVMe" with basis "EAN"
    And the queue is empty

  Scenario: The answer "ignore"
    Given product "P1" is "WD Black SN770 1TB"
    And MLB123 is shown as "WD Black SN770 2TB NVMe"
    When the listings are collected and identified
    And a person answers "ignore" about MLB123
    And the listings are collected and identified
    Then MLB123 is "ignored" and has no product
    And the queue is empty

  Scenario: A bundle is ignored
    Given product "P1" is "Ryzen 5 7600" with EAN "0730143314442"
    And MLB123 is shown as "Ryzen 5 7600 + Placa Mãe B650" with EAN "0730143314442"
    When the listings are collected and identified
    Then MLB123 is "ignored" and has no product
    And the queue is empty

  Scenario: An equal text links by itself
    Given product "P1" is "WD Black SN770 1TB" with brand "WD" and model "Black SN770 1TB"
    And MLB123 is shown as "WD BLACK SN770 1 TB"
    When the listings are collected and identified
    Then MLB123 is linked to "P1" with basis "TEXT"
    And the queue is empty

  Scenario: A plan counts a doubtful text until it is answered
    Given product "P1" is "WD Black SN770 1TB"
    And MLB123 is shown as "WD Black SN770 2TB NVMe"
    When the listings are collected and identified
    And a plan is made for "P1"
    Then the plan buys nothing and shows 1 listing awaiting review
    When a person answers "same" as "P1" about MLB123
    And a plan is made for "P1"
    Then the plan buys MLB123 and shows no listing awaiting review
