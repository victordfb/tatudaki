Feature: Pichau connector

  Scenario: A product page gives card and PIX prices, codes, condition and seller
    Given the saved Pichau page of "Ryzen 5 7600"
    When Pichau is searched
    Then its snapshot has card R$ 1,176.35 and PIX R$ 999.90
    And its stock is unknown, which means available
    And its EAN is "0730143314442", its MPN is "100-100001015BOX" and its brand is "AMD"
    And its condition is new and its seller is "pichau"

  Scenario: An unavailable product is recorded with stock 0 and its listing stays open
    Given a Pichau listing seen in stock
    And its page now shows "Produto indisponível"
    When Pichau is collected again
    Then it has 2 snapshots and the last one has stock 0
    And a planning offer with the last snapshot provides 0 units
    And the listing is open

  Scenario: A renamed product keeps its listing
    Given the "Ryzen 5 7600" listing of Pichau is open
    And its address now leads to the same product at a new address
    When Pichau is collected again
    Then the Pichau run completes with 0 failed reads and 1 snapshot
    And it is the same listing, with the new address and 2 snapshots

  Scenario: An address that now leads to another product is one failed read
    Given Pichau has 3 open listings
    And the address of the second one now leads to another product
    When Pichau is collected again
    Then the Pichau run completes with 1 failed read and 2 snapshots
    And the second listing is open and unchanged
    And Pichau still has 3 listings

  Scenario Outline: One damaged page is one failed read
    Given Pichau has 3 open listings
    And the page of the second one is damaged: <damage>
    When Pichau is collected again
    Then the Pichau run completes with 1 failed read and 2 snapshots
    And the second listing is open and unchanged

    Examples:
      | damage                    |
      | no embedded data          |
      | prices that are missing   |
      | a title cut inside a char |
      | a SKU cut inside a char   |
      | another seller            |

  Scenario: Kabum completes when Pichau fails completely
    Given every Pichau page is damaged
    When Kabum and Pichau are searched
    Then the Pichau run fails as "unreadable"
    And the Kabum run completes with 1 snapshot
