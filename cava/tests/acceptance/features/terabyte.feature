Feature: Terabyte connector

  Scenario: A card-only product has no PIX price
    Given a saved Terabyte page with a card price only and no PIX rule configured
    When Terabyte is searched
    Then its snapshot has card R$ 899.00 and no PIX price
    And its planning offer has only a card price

  Scenario: A product page gives card and PIX prices, stock and codes
    Given the saved Terabyte page of "Ryzen 5 7600"
    When Terabyte is searched
    Then its snapshot has card R$ 1,149.90 and PIX R$ 977.42
    And its stock is unknown, which means available
    And its EAN is "0730143314442", its MPN is "100-100001015BOX" and its brand is "AMD"
    And its condition is new and its seller is "terabyte"

  Scenario: An unavailable product is recorded with stock 0 and its listing stays open
    Given a Terabyte listing seen in stock
    And its page now shows "Produto indisponível"
    When Terabyte is collected again
    Then it has 2 snapshots and the last one has stock 0
    And the listing is open

  Scenario: A renamed product keeps its listing
    Given the "Ryzen 5 7600" listing of Terabyte is open
    And its address now leads to the same number with a new name
    When Terabyte is collected again
    Then the Terabyte run completes with 0 failed reads and 1 snapshot
    And it is the same listing, with the new address and 2 snapshots

  Scenario: An address that now leads to another product is one failed read
    Given Terabyte has 3 open listings
    And the address of the second one now leads to another product
    When Terabyte is collected again
    Then the Terabyte run completes with 1 failed read and 2 snapshots
    And the second listing is open and unchanged
    And Terabyte still has 3 listings

  Scenario Outline: One damaged page is one failed read
    Given Terabyte has 3 open listings
    And the page of the second one is damaged: <damage>
    When Terabyte is collected again
    Then the Terabyte run completes with 1 failed read and 2 snapshots
    And the second listing is open and unchanged

    Examples:
      | damage                          |
      | no JSON-LD                      |
      | prices that are missing         |
      | a price with no payment method  |
      | two different PIX prices        |
      | a title cut inside a char       |
      | another seller                  |

  Scenario: Kabum and Pichau complete when Terabyte fails completely
    Given every Terabyte page is damaged
    When Kabum, Pichau and Terabyte are searched
    Then the Terabyte run fails as "unreadable"
    And the Kabum run completes with 1 snapshot
    And the Pichau run completes with 1 snapshot
