Feature: Kabum connector

  Scenario: A product page gives card and PIX prices, codes, condition and seller
    Given the saved Kabum page of "Ryzen 5 7600"
    When Kabum is searched
    Then its snapshot has card R$ 1,099.90 and PIX R$ 989.91
    And its EAN is "0730143314442" and its MPN is "100-100001015BOX"
    And its condition is new and its seller is "kabum"

  Scenario: A limit per CPF bounds the units an offer provides
    Given the saved Kabum page of a product with "limite de 2 por CPF" in stock
    When Kabum is searched
    Then its per-customer limit is 2
    And a planning offer with its stock and limit provides at most 2 units

  Scenario: An out-of-stock page is recorded and the listing stays open
    Given a Kabum listing seen in stock
    And its page now shows "Esgotado"
    When Kabum is collected again
    Then it has 2 snapshots and the last one has stock 0
    And the listing is open

  Scenario: A marketplace product belongs to its seller
    Given the saved Kabum page of a product sold by a partner
    When Kabum is searched
    Then the listing has source "kabum" and the partner's seller id
    And only the partner's id and public name are stored

  Scenario Outline: One damaged page is one failed read
    Given Kabum has 3 open listings
    And the page of the second one is damaged: <damage>
    When Kabum is collected again
    Then the Kabum run completes with 1 failed read and 2 snapshots
    And the 3 listings are open

    Examples:
      | damage                             |
      | no embedded data                   |
      | a price that is missing            |
      | a title cut inside a char          |
      | a partner's name cut inside a char |
      | a warranty at 1x de R$ 99,90       |

  Scenario: Codes cut inside a char do not cost the price
    Given Kabum has 3 open listings
    And the codes of the second one are cut inside a char
    When Kabum is collected again
    Then the Kabum run completes with 0 failed reads and 3 snapshots
    And the 3 listings are open
    And the second listing keeps its earlier codes

  Scenario: Another source completes when Kabum fails completely
    Given every Kabum page is damaged
    When Kabum and Pichau are searched
    Then the Kabum run fails as "unreadable"
    And the Pichau run completes with 1 snapshot
