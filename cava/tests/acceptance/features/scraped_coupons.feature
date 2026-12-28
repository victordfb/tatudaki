Feature: Coupons read from a store's promotions page

  Scenario: A coupon on the promotions page is stored unverified with its provenance
    Given the saved Pichau promotions page
    And the clock is 28/12/2026 09:00
    When the coupons of Pichau promotions are collected
    Then the report says 1 added and 0 seen again
    And the coupon list has exactly 1 coupon
    And PICH5 is a Pichau coupon of 5 percent, scraped from "pichau-promotions" and unverified
    And the eligibility of PICH5 is unknown and it has no product list
    And PICH5 was first and last seen on 28/12/2026 09:00
    And the history of PICH5 has 1 event, added by "scraper:pichau-promotions"

  Scenario: Collecting again the next day does not duplicate the coupon
    Given the saved Pichau promotions page
    And the clock is 28/12/2026 09:00
    And the coupons of Pichau promotions were collected
    And the clock is 29/12/2026 09:00
    When the coupons of Pichau promotions are collected
    Then the report says 0 added and 1 seen again
    And the coupon list has exactly 1 coupon
    And PICH5 was first seen on 28/12/2026 09:00 and last seen on 29/12/2026 09:00
    And the history of PICH5 has 1 event, added by "scraper:pichau-promotions"

  Scenario: A coupon for the whole site has known eligibility
    Given the Pichau promotions page lists TATU10 as "10% em todo o site"
    And the clock is 28/12/2026 09:00
    When the coupons of Pichau promotions are collected
    Then the eligibility of TATU10 is known

  Scenario: A scraped coupon counts only in the optimistic total until a person verifies it
    Given a Pichau order subtotal R$ 1,200.00 PIX
    And the saved Pichau promotions page
    And the clock is 28/12/2026 09:00
    And the coupons of Pichau promotions were collected
    When a plan is made
    Then the primary discount is R$ 0.00 and the optimistic discount is R$ 60.00

  Scenario: A coupon a person marked as failed stays failed when the page lists it again
    Given the saved Pichau promotions page
    And the clock is 28/12/2026 09:00
    And the coupons of Pichau promotions were collected
    And "victor" marked PICH5 as failed on 28/12/2026 10:00
    And the clock is 29/12/2026 09:00
    When the coupons of Pichau promotions are collected
    Then the coupon list shows PICH5 as failed
    And PICH5 was first seen on 28/12/2026 09:00 and last seen on 29/12/2026 09:00

  Scenario: A verified coupon stays verified when the page lists it again
    Given the saved Pichau promotions page
    And the clock is 28/12/2026 09:00
    And the coupons of Pichau promotions were collected
    And "ana" verified PICH5 on 28/12/2026 10:00
    And the clock is 29/12/2026 09:00
    When the coupons of Pichau promotions are collected
    Then the coupon list shows PICH5 as verified
    And PICH5 was verified on 28/12/2026 10:00

  Scenario: A page that cannot be read stores nothing and the report says why
    Given the Pichau promotions page is not a promotions page
    And the clock is 28/12/2026 09:00
    When the coupons of Pichau promotions are collected
    Then the report failed as "unreadable"
    And the coupon list has exactly 0 coupons

  Scenario: A page that says there are no coupons stores nothing and is not a failure
    Given the Pichau promotions page says there are no coupons
    And the clock is 28/12/2026 09:00
    When the coupons of Pichau promotions are collected
    Then the report says 0 added and 0 seen again
    And the coupon list has exactly 0 coupons
