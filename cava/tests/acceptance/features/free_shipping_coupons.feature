Feature: Free-shipping coupons and verified vs optimistic totals

  Scenario: Stackable free shipping with a percent coupon
    Given a Terabyte order subtotal R$ 1,600.00, shipping R$ 45.00, no threshold
    And FRETEGRATIS stackable free shipping min R$ 1,000.00 and TERA5 5% non-stackable cap R$ 200.00
    When fixture.json is planned with CreateBuyPlan
    Then shipping R$ 0.00, TERA5 discount R$ 80.00, pay now R$ 1,520.00
    And FRETEGRATIS waives the Terabyte shipping

  Scenario: Two totals
    Given a Kabum order subtotal R$ 2,000.00 PIX
    And verified TATU10 worth R$ 150.00
    And a Pichau order subtotal R$ 1,200.00 PIX
    And unverified PICH5 worth R$ 60.00
    When fixture.json is planned with CreateBuyPlan
    Then the primary total includes -150.00 only and the optimistic total -210.00

  Scenario: Failed coupon
    Given a Kabum order subtotal R$ 2,000.00 PIX
    And verified TATU10 worth R$ 150.00
    And a Pichau order subtotal R$ 1,200.00 PIX
    And unverified PICH5 worth R$ 60.00
    And PICH5 is marked failed
    When fixture.json is planned with CreateBuyPlan
    Then PICH5 is excluded from both totals
    And the primary total includes -150.00 only and the optimistic total -150.00

  Scenario: Free-shipping coupon minimum not met
    Given a Terabyte order subtotal R$ 900.00, shipping R$ 45.00, no threshold
    And verified FRETEGRATIS free shipping min R$ 1,000.00
    When fixture.json is planned with CreateBuyPlan
    Then the Terabyte order has shipping R$ 45.00
    And the total is R$ 945.00

  Scenario: An unverified free-shipping coupon lowers only the optimistic total
    Given a Terabyte order subtotal R$ 1,600.00, shipping R$ 45.00, no threshold
    And unverified FRETEGRATIS free shipping min R$ 1,000.00
    When fixture.json is planned with CreateBuyPlan
    Then the total is R$ 1,645.00
    And the optimistic total is R$ 1,600.00

  Scenario: A coupon with unknown eligibility counts only in the optimistic total (BR-DSC-2)
    Given a Kabum order subtotal R$ 2,000.00 PIX
    And verified TATU10 worth R$ 150.00 limited to an unknown category
    When fixture.json is planned with CreateBuyPlan
    Then the total is R$ 2,000.00
    And the optimistic total is R$ 1,850.00
