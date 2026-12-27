Feature: Product identification by codes

  Scenario: Listings from different sources (US-COL-3)
    Given product "P1" has EAN "0730143314442"
    And the saved Pichau page of "Ryzen 5 7600" shows EAN "730143314442"
    When the sources are collected and the listings identified
    Then the Pichau listing is linked to "P1" with basis "EAN"

  Scenario: Invalid EAN
    Given product "P1" has brand "AMD" and MPN "100100001015BOX"
    And Kabum shows a new item with EAN "0730143314443", brand "AMD" and MPN "100-100001015BOX"
    When the sources are collected and the listings identified
    Then the Kabum listing is linked to "P1" with basis "MPN"

  Scenario: The same product at several sources, new and used
    Given product "P1" has EAN "0730143314442"
    And the saved Pichau page of "Ryzen 5 7600" shows EAN "730143314442"
    And Kabum shows a new item with EAN "0730143314442"
    And Terabyte shows a used item with EAN "00730143314442"
    When the sources are collected and the listings identified
    Then the Pichau listing is linked to "P1" with basis "EAN"
    And the Kabum listing is linked to "P1" with basis "EAN"
    And the Terabyte listing is linked to "P1" with basis "EAN"
    And the Kabum listing is new and the Terabyte listing is used

  Scenario: Codes of two products are a conflict
    Given product "P1" has EAN "0730143314442"
    And product "P2" has brand "AMD" and MPN "100-100001015BOX"
    And Kabum shows a new item with EAN "0730143314442", brand "AMD" and MPN "100-100001015BOX"
    When the sources are collected and the listings identified
    Then the Kabum listing is in conflict between "P1" by EAN and "P2" by MPN, and has no product

  Scenario: The codes of a page change
    Given product "P1" has EAN "0730143314442"
    And product "P2" has EAN "4006381333931"
    And product "P3" has brand "AMD" and MPN "100-1"
    And Kabum shows a new item with EAN "0730143314442"
    When the sources are collected and the listings identified
    Then the Kabum listing is linked to "P1" with basis "EAN"
    When Kabum shows a new item with EAN "4006381333931"
    And the sources are collected and the listings identified
    Then the Kabum listing is linked to "P2" with basis "EAN"
    When Kabum shows a new item with EAN "4006381333931", brand "AMD" and MPN "100-1"
    And the sources are collected and the listings identified
    Then the Kabum listing is in conflict between "P2" by EAN and "P3" by MPN, and has no product
    When Kabum shows a new item with EAN "5901234123457", brand "AMD" and MPN "999"
    And the sources are collected and the listings identified
    Then the Kabum listing is unmatched and has no product

  Scenario: A product added after its listing was collected
    Given Kabum shows a new item with EAN "0730143314442"
    When the sources are collected and the listings identified
    Then the Kabum listing is unmatched and has no product
    When product "P1" is added with EAN "0730143314442"
    And the listings are identified
    Then the Kabum listing is linked to "P1" with basis "EAN"

  Scenario: A second collection keeps the link
    Given product "P1" has EAN "0730143314442"
    And Kabum shows a new item with EAN "0730143314442"
    When the sources are collected and the listings identified
    And the sources are collected again
    Then the Kabum listing has 2 snapshots and still belongs to "P1"
    When the listings are identified
    Then nothing changed since the last collection
