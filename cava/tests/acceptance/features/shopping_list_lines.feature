Feature: Shopping-list lines by product identifiers

  Scenario: Unknown product created
    Given no product has EAN "4711081234562"
    When a list with this row is planned
      | qty | EAN           | brand | model                     |
      | 1   | 4711081234562 | Galax | RTX 4070 Super 1-Click OC |
    Then the product "Galax RTX 4070 Super 1-Click OC" is created with EAN "4711081234562"
    And it is watched
    And line 1 is unfulfillable because of "no_offers"

  Scenario: Unknown product created, with the EAN written in the issue
    Given no product has EAN "4711081234567"
    When a list with this row is planned
      | qty | EAN           | brand | model                     |
      | 1   | 4711081234567 | Galax | RTX 4070 Super 1-Click OC |
    Then the product "Galax RTX 4070 Super 1-Click OC" is created without an EAN
    And it is watched
    And line 1 reports the ignored code "4711081234567"

  Scenario: Contradictory line rejected
    Given product "P1" has EAN "0730143314442" and is offered at 1100.00
    And product "P2" has brand "AMD" and MPN "100-1"
    And product "P3" has EAN "4006381333931" and is offered at 299.90
    When a list with these rows is planned
      | qty | EAN           | MPN   | brand |
      | 1   | 0730143314442 | 100-1 | AMD   |
      | 1   | 4006381333931 |       |       |
    Then line 1 is reported as "identifier conflict"
    And the plan buys 1 "P3" for line 2 and is incomplete
    And the detail of line 1 names "P1" and "P2"
    And only "P3" is watched

  Scenario: A rejection survives a restart
    Given product "P1" has EAN "0730143314442" and is offered at 1100.00
    And product "P2" has brand "AMD" and MPN "100-1"
    When a list with these rows is planned
      | qty | EAN           | MPN   | brand |
      | 1   | 0730143314442 | 100-1 | AMD   |
    And the app is closed and opened again
    Then line 1 is reported as "identifier conflict"
    And the plan has no orders and is listed as incomplete

  Scenario: The cheaper alternative is bought
    Given product "P1" has EAN "0730143314442" and is offered at 1100.00
    And product "P3" has EAN "4006381333931" and is offered at 299.90
    When a list with these rows is planned
      | qty | EAN          | alternatives  |
      | 2   | 730143314442 | 4006381333931 |
    Then the plan buys 2 "P3" for line 1 and is complete
    And line 1 accepts "P1, P3"

  Scenario: A bad alternative rejects a line whose main item is fine
    Given product "P1" has EAN "0730143314442" and is offered at 1100.00
    And product "P2" has brand "AMD" and MPN "100-1"
    And product "P3" has EAN "4006381333931" and is offered at 299.90
    When a list with these rows is planned
      | qty | EAN           | alternatives            |
      | 1   | 4006381333931 | 0730143314442,100-1,AMD |
    Then line 1 is reported as "identifier conflict"
    And the plan has no orders and is listed as incomplete
    And nothing is watched

  Scenario: A listing collected before its product existed is bought in the same request
    Given a listing with EAN "4711081234562" that no product has is offered at 3999.00
    When a list with these rows is planned
      | qty | EAN           | brand | model    |
      | 1   | 4711081234562 | Galax | RTX 4070 |
      | 1   | 4711081234562 |       |          |
    Then the product "Galax RTX 4070" is created with EAN "4711081234562"
    And the plan costs 7998.00 and is complete

  Scenario: The same brand and model pasted twice is one product
    When a list with this row is planned
      | qty | brand | model    |
      | 1   | Galax | RTX 4070 |
    And a list with this row is planned
      | qty | brand | model    |
      | 1   | GALAX | RTX-4070 |
    Then there is 1 product

  Scenario: Linking a listing to another product changes only later plans
    Given product "P1" has EAN "0730143314442" and is offered at 1100.00
    And product "P3" has EAN "4006381333931" and is offered at 299.90
    When a list with these rows is planned
      | qty | EAN           |
      | 1   | 4006381333931 |
    And the listing of "P3" shows the EAN of "P1" and is identified again
    Then the saved plan is unchanged
    When a list with these rows is planned
      | qty | EAN           |
      | 1   | 4006381333931 |
    Then line 1 is unfulfillable because of "no_offers"

  Scenario: A malformed list creates nothing
    When this text is read
      """
      qty;EAN;MPN;brand;model
      0;4711081234562;;Galax;RTX 4070
      1;5901234123457;;Asus;Dual
      1;4,71108E+12;;Asus;TUF
      """
    Then the list is refused with problems in rows "2, 4"
    And nothing is created, watched or saved

  Scenario: An invalid request creates nothing
    When a list with a blank name and the unknown EAN "4711081234562" is sent
    Then the request is refused as an invalid shopping list
    And nothing is created, watched or saved

  Scenario: A text candidate never resolves a line by itself
    Given product "P1" is "WD Black SN770 1TB" with brand "WD" and model "Black SN770 1TB"
    And listing "L1" is shown as "WD BLACK SN770 2TB NVMe"
    When the listings are collected and identified
    Then L1 is "doubtful" and has no product
    And the queue asks about L1 with the candidates "P1 by TEXT"
    When a list with this row is planned
      | qty | brand | model          |
      | 1   | WD    | Black SN770 2TB |
    Then line 1 creates and accepts the product "WD Black SN770 2TB"
    And the plan has no orders and is listed as incomplete

  Scenario: Creating a product opens review items for close listings
    Given product "P1" is "WD Black SN770 1TB" with EAN "0730143314442"
    And listing "L1" is shown as "WD BLACK SN770 2TB NVMe"
    When the listings are collected
    Then the queue is empty
    When a list with these rows is planned
      | qty | EAN           | brand | model    |
      | 1   | 4711081234562 | Galax | RTX 4070 |
      | 1   | 0730143314442 |       |          |
    Then the queue asks about L1 with the candidates "P1 by TEXT"
    And the plan shows 1 listing awaiting review

  Scenario: A remembered answer still wins when planning creates a product
    Given product "P1" is "WD Black SN770 1TB"
    And listing "L1" is shown as "WD BLACK SN770 2TB NVMe"
    When the listings are collected and identified
    And a person answers "same" as "P1" about L1
    Then L1 is linked to "P1" with basis "ANSWER"
    And the queue is empty
    When a list with this row is planned
      | qty | EAN           | brand | model    |
      | 1   | 4711081234562 | Galax | RTX 4070 |
    Then L1 is linked to "P1" with basis "ANSWER"
    And the queue is empty
