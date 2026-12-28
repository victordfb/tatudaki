Feature: Watchlist and price alerts
  After each monitoring run Cava tells the purchaser when a saved list got cheaper, when a watched item is
  below its target price or at its 90-day low, and when a newly verified coupon lowers a saved list. The same
  condition never alerts twice.

  Scenario: A saved list that got 3.5% cheaper raises an alert and moves its reference
    Given the saved list "3 PCs" is priced at R$ 10,000.00 and its reference total is R$ 10,000.00
    When the next run re-optimizes the list to R$ 9,650.00
    Then the in-app list has 1 open "list_cheaper" alert titled "3 PCs: lista 3,5% mais barata"
    And the reference total of "3 PCs" is R$ 9,650.00
    And the Windows channel received 1 alert

  Scenario: A saved list that got only 2% cheaper raises no alert
    Given the saved list "3 PCs" is priced at R$ 10,000.00 and its reference total is R$ 10,000.00
    When the next run re-optimizes the list to R$ 9,800.00
    Then the in-app list has 0 "list_cheaper" alerts
    And the reference total of "3 PCs" is R$ 10,000.00
    And the Windows channel received 0 alerts

  Scenario: An item below its target price alerts once even when it gets cheaper again
    Given "RTX 5070" is on the watchlist with a target price of R$ 3,500.00
    When the run at 08:00 sees it at R$ 3,499.90
    And the run at 11:00 sees it at R$ 3,450.00
    Then the in-app list has 1 "price_below_target" alert
    And the Windows channel received 1 alert

  Scenario: An item at exactly its target price does not alert
    Given "RTX 5070" is on the watchlist with a target price of R$ 3,500.00
    When the run at 08:00 sees it at R$ 3,500.00
    Then the in-app list has 0 "price_below_target" alerts

  Scenario Outline: The 90-day low needs at least 14 days of history
    Given "RTX 5070" is on the watchlist with <days> days of history at R$ 3,600.00
    When the run at 08:00 sees it at R$ 3,500.00
    Then the in-app list has <alerts> "price_90_day_low" alerts

    Examples:
      | days | alerts |
      | 10   | 0      |
      | 13   | 0      |
      | 14   | 1      |
      | 60   | 1      |

  Scenario: A coupon verified since the previous plan and applied by the new one lowers the list
    Given the saved list "3 PCs" is priced at R$ 10,000.00 and its reference total is R$ 10,000.00
    And the coupon "promo10" of Kabum, 10% off, is verified after that plan
    When the next run still sees the part of the list at R$ 10,000.00
    Then the in-app list has 1 open "coupon_lowers_list" alert titled "Cupom PROMO10 (Kabum) baixou a lista "3 PCs""

  Scenario: A coupon that was already verified before the previous plan is not news
    Given the coupon "promo10" of Kabum, 10% off, is verified before the saved list "3 PCs" is planned with its part at R$ 10,000.00
    When the next run sees the part of the list at R$ 9,000.00
    Then the in-app list has 0 "coupon_lowers_list" alerts

  Scenario: Removing an item clears its open alerts
    Given "RTX 5070" is on the watchlist with a target price of R$ 3,500.00
    And the run at 08:00 sees it at R$ 3,400.00
    When "RTX 5070" is removed from the watchlist
    Then the in-app list has 1 "price_below_target" alert, cleared
