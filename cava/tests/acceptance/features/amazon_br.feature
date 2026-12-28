Feature: Amazon BR connector

  Scenario: A product page gives card and PIX prices, codes, stock and seller
    Given the saved Amazon BR page of "Ryzen 5 7600"
    When Amazon BR is searched
    Then its snapshot has card R$ 1,176.35 and PIX R$ 999.90
    And its stock is unknown, which means available
    And its EAN is "0730143314442", its MPN is "100-100001015BOX" and its brand is "AMD"
    And its condition is new and its seller is "amazon-br"

  Scenario: A third-party seller is a separate listing and a separate order group
    Given Amazon sells one product and the seller "Loja Exemplo" sells another
    When Amazon BR is searched
    Then there are 2 open listings with one snapshot each
    And their planning offers belong to the order groups "Amazon BR" and "Amazon BR · Loja Exemplo"

  Scenario: A page that now shows another seller closes the old listing and opens the new one
    Given the "Ryzen 5 7600" listing sold by Amazon is open
    And its page now shows the seller "Loja Exemplo"
    When Amazon BR is collected again
    Then the listing of Amazon is closed and keeps its snapshot
    And the same product is an open listing of "A2EXAMPLE0001" with 1 snapshot

  Scenario: A sold-out page that names no seller records stock 0 for the known seller
    Given the "Ryzen 5 7600" listing sold by Amazon is open
    And its page now shows a sold-out product with no seller
    When Amazon BR is collected again
    Then the listing has 2 snapshots and the last one has stock 0 and no price
    And the listing is open

  Scenario: A Prime-only price is never stored
    Given the only price of a product is for Prime members
    When Amazon BR is searched
    Then the run fails as "unreadable" with 0 snapshots
    And nothing is stored for the product

  Scenario Outline: One damaged page is one failed read
    Given Amazon BR has 3 open listings
    And the page of the second one is damaged: <damage>
    When Amazon BR is collected again
    Then the Amazon BR run completes with 1 failed read and 2 snapshots
    And the second listing is open and unchanged

    Examples:
      | damage                      |
      | no title                    |
      | contradictory main prices   |
      | an unknown availability     |
      | a title cut inside a char   |
      | an address led to a product |

  Scenario: Kabum completes when Amazon BR fails completely
    Given every Amazon BR page is damaged
    When Kabum and Amazon BR are searched
    Then the Amazon BR run fails as "unreadable"
    And the Kabum run completes with 1 snapshot
