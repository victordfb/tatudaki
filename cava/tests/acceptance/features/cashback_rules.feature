Feature: Cashback rules stored in the Discounts context

  Background:
    Given the known sources Kabum, Pichau and Terabyte
    And the clock is 20/12/2026 14:00

  Scenario: A typed-in portal rule earns capped cashback that is shown apart from pay now
    Given the portal rule "Méliuz" 3% at Kabum with cap R$ 100.00 is entered
    And a Kabum order of R$ 4,346.70 PIX with a coupon of R$ 150.00 and free shipping
    When a plan is made from the stored cashback rules
    Then pay now R$ 4,196.70, cashback R$ 100.00, real total R$ 4,096.70
    And the Kabum order earns R$ 100.00 from Méliuz
    And the stored rule shows 3% with cap R$ 100.00 for Méliuz at Kabum

  Scenario: Switching the provider off removes its cashback from the next plan and keeps the history
    Given the portal rule "Méliuz" 2% at Kabum with cap R$ 100.00 is entered
    And the portal rule "Méliuz" 3% at Kabum with cap R$ 100.00 is entered
    And a Kabum order of R$ 4,346.70 PIX with a coupon of R$ 150.00 and free shipping
    And a plan is made from the stored cashback rules
    When Méliuz is switched off
    And a plan is made from the stored cashback rules
    Then cashback R$ 0.00 and real total R$ 4,196.70
    And the first plan still shows cashback R$ 100.00
    And the rule list with history shows Méliuz at Kabum versions 1, 2
    And the current rule list shows Méliuz at Kabum as switched off
    And the switch change log has 1 entry

  Scenario: Switching the provider on again brings the same rules back
    Given the portal rule "Méliuz" 3% at Kabum with cap R$ 100.00 is entered
    And a Kabum order of R$ 4,346.70 PIX with a coupon of R$ 150.00 and free shipping
    And Méliuz is switched off
    When Méliuz is switched on
    And a plan is made from the stored cashback rules
    Then pay now R$ 4,196.70, cashback R$ 100.00, real total R$ 4,096.70
    And the switch change log has 2 entries

  Scenario: One portal per order and the source's own program stacks
    Given the portal rule "Méliuz" 3% at Kabum is entered
    And the portal rule "Cuponomia" 5% at Kabum is entered
    And the own program rule 1% at Kabum is entered
    And a Kabum order of R$ 2,000.00 PIX with free shipping
    When a plan is made from the stored cashback rules
    Then the Kabum order earns R$ 100.00 from Cuponomia and R$ 20.00 from Kabum
    And pay now R$ 2,000.00, cashback R$ 120.00, real total R$ 1,880.00

  Scenario: A rule that is voided by outside coupons keeps its flag
    Given the portal rule "Méliuz" 3% at Kabum with cap R$ 50.00 voiding with outside coupons is entered
    And a Kabum order of R$ 2,000.00 PIX with a coupon of R$ 100.00 and free shipping
    When a plan is made from the stored cashback rules
    Then that order's cashback is R$ 0.00

  Scenario: A rule earns until the end of its last valid day in Sao Paulo
    Given the portal rule "Méliuz" 3% at Kabum with cap R$ 50.00 valid until 31/12/2026 is entered
    And a Kabum order of R$ 2,000.00 PIX with free shipping
    And the clock is 31/12/2026 23:30
    When a plan is made from the stored cashback rules
    Then cashback R$ 50.00 and real total R$ 1,950.00
    When the clock is 01/01/2027 00:30
    And a plan is made from the stored cashback rules
    Then cashback R$ 0.00 and real total R$ 2,000.00
    And the current rule list still shows Méliuz at Kabum

  Scenario: A rule dated in the past is refused
    When the portal rule "Méliuz" 3% at Kabum valid until 19/12/2026 is entered
    Then the entry is refused as an invalid rule
    And the rule list with history is empty

  Scenario: A source Cava does not know is refused
    When the portal rule "Méliuz" 3% at Loja Desconhecida is entered
    Then the entry is refused as an unknown source
    And the rule list with history is empty

  Scenario: Reading the portal page stores its rules and plans use them
    Given the Méliuz page is the hand-built store list
    And a Kabum order of R$ 2,000.00 PIX with free shipping
    When Méliuz is refreshed
    Then the refresh added 2, changed 0, unchanged 0, ended 0, skipped 0, ignored 1, unreadable 1
    And the current rule list shows Méliuz at Kabum 3% and Méliuz at Pichau 2.5%
    When a plan is made from the stored cashback rules
    Then cashback R$ 60.00 and real total R$ 1,940.00

  Scenario: Refreshing the same page again changes nothing
    Given the Méliuz page is the hand-built store list
    And Méliuz is refreshed
    When Méliuz is refreshed
    Then the refresh added 0, changed 0, unchanged 2, ended 0, skipped 0, ignored 1, unreadable 1
    And the rule list with history shows Méliuz at Kabum versions 1

  Scenario: A new rate on the page closes the old version and opens a new one
    Given the Méliuz page is the hand-built store list
    And Méliuz is refreshed
    And the Méliuz page shows Kabum at 4%
    When Méliuz is refreshed
    Then the refresh added 0, changed 1, unchanged 1, ended 0, skipped 0, ignored 1, unreadable 1
    And the rule list with history shows Méliuz at Kabum versions 1, 2
    And the current rule list shows Méliuz at Kabum 4% and Méliuz at Pichau 2.5%

  Scenario: A rule typed in by hand is never replaced by a refresh
    Given the portal rule "Méliuz" 5% at Kabum with cap R$ 80.00 is entered
    And the Méliuz page is the hand-built store list
    And a Kabum order of R$ 2,000.00 PIX with free shipping
    When Méliuz is refreshed
    Then the refresh added 1, changed 0, unchanged 0, ended 0, skipped 1, ignored 1, unreadable 1
    When a plan is made from the stored cashback rules
    Then cashback R$ 80.00 and real total R$ 1,920.00

  Scenario: A store the page no longer lists is ended and its history stays
    Given the Méliuz page is the hand-built store list
    And Méliuz is refreshed
    And the Méliuz page lists only Kabum at 3%
    When Méliuz is refreshed
    Then the refresh added 0, changed 0, unchanged 1, ended 1, skipped 0, ignored 0, unreadable 0
    And the current rule list shows Méliuz at Kabum 3%
    And the rule list with history shows Méliuz at Pichau versions 1

  Scenario Outline: A portal that cannot be read changes nothing
    Given the Méliuz page is the hand-built store list
    And Méliuz is refreshed
    And the Méliuz page <problem>
    When Méliuz is refreshed
    Then the refresh failed as <kind>
    And the failure holds no page content
    And the current rule list shows Méliuz at Kabum 3% and Méliuz at Pichau 2.5%
    And the rule list with history shows Méliuz at Kabum versions 1

    Examples:
      | problem                   | kind         |
      | cannot be loaded          | unreachable  |
      | asks for a human check    | human_check  |
      | is not a store list       | unreadable   |
      | lists no stores           | unreadable   |

  Scenario: A portal Cava cannot read is reported
    When Cuponomia is refreshed
    Then the refresh failed as an unknown portal
