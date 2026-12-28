Feature: Coverage report of a shopping list

  Scenario: Each line shows the sources with a linked fresh offer
    Given the products "P1", "P2" and "P3" exist
    And "P1" has a fresh offer at "Kabum"
    And "P2" has a fresh offer at "Kabum"
    And "P2" has a fresh offer at "Pichau"
    When the coverage report of a list of "P1", "P2" and "P3" is read
    Then line 1 is covered by "Kabum"
    And line 2 is covered by "Kabum, Pichau"
    And line 3 is covered by nothing
    And the summary is "2/3 found on 4 sources"

  Scenario: A stale offer or a failing source does not count
    Given the products "P1", "P2" and "P3" exist
    And "P1" has an offer at "Kabum" seen 30 hours ago
    And "P2" has a fresh offer at "Pichau"
    And "P2" has a fresh offer at "Terabyte"
    And the source "Pichau" is failing
    When the coverage report of a list of "P1", "P2" and "P3" is read
    Then line 1 is covered by nothing
    And line 2 is covered by "Terabyte"
    And the summary is "1/3 found on 4 sources"

  Scenario: A line with an unknown product is not found and nothing is created
    Given the products "P1" exist
    And "P1" has a fresh offer at "Kabum"
    When the coverage report of a list of "P1" and "P9" is read
    Then line 1 is covered by "Kabum"
    And line 2 has the problem "no_products"
    And the summary is "1/2 found on 4 sources"
    And no product was created and nothing is watched

  Scenario: An unreadable list gives every problem
    Given the products "P1" exist
    When the coverage report of this text is read
      """
      qty;EAN;MPN;brand;model;alternatives;used_allowed
      0;;;AMD;One;;
      x;;;AMD;Two;;
      """
    Then the report is refused with 2 problems
    And no product was created and nothing is watched

  Scenario: The review backlog counts a listing once
    Given the products "P1", "P2" and "P3" exist
    And a listing waits for a person to say whether it is "P1" or "P2"
    When the coverage report of a list of "P1", "P2" and "P3" is read
    Then the review backlog is 1
    And line 1 awaits 1 review
    And line 2 awaits 1 review
    And line 3 awaits 0 reviews
