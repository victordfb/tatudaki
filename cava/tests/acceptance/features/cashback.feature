Feature: Cashback and the real total

  Scenario: Cashback capped and shown separately
    Given a Kabum order subtotal R$ 2,000.00 PIX, coupon R$ 100.00, free shipping
    And Kabum cashback 3% cap R$ 50.00 min R$ 500.00
    When fixture.json is planned with CreateBuyPlan
    Then pay now R$ 1,900.00, cashback R$ 50.00, real total R$ 1,850.00
    And the Kabum order earns R$ 50.00 from Méliuz

  Scenario: Provider switched off
    Given a Kabum order subtotal R$ 2,000.00 PIX, coupon R$ 100.00, free shipping
    And Kabum cashback 3% cap R$ 50.00 min R$ 500.00
    And the Kabum cashback provider is disabled
    When fixture.json is planned with CreateBuyPlan
    Then cashback R$ 0.00 and real total R$ 1,900.00

  Scenario: Voided by an outside coupon
    Given a Kabum order subtotal R$ 2,000.00 PIX
    And verified TATU10 worth R$ 100.00 from a promo page
    And Kabum cashback 3% cap R$ 50.00 min R$ 500.00
    And portal rule "void with third-party coupons"
    When fixture.json is planned with CreateBuyPlan
    Then the TATU10 discount is R$ 100.00
    And that order's cashback is R$ 0.00

  Scenario: The optimizer drops an outside coupon worth less than the cashback it voids
    Given a Kabum order subtotal R$ 2,000.00 PIX
    And verified TATU10 worth R$ 30.00 from a promo page
    And Kabum cashback 3% cap R$ 50.00 min R$ 500.00
    And portal rule "void with third-party coupons"
    When fixture.json is planned with CreateBuyPlan
    Then TATU10 is not applied
    And pay now R$ 2,000.00, cashback R$ 50.00, real total R$ 1,950.00

  Scenario: A coupon from the same portal keeps the cashback
    Given a Kabum order subtotal R$ 2,000.00 PIX
    And verified MELIUZ100 worth R$ 100.00 from the Méliuz portal
    And Kabum cashback 3% cap R$ 50.00 min R$ 500.00
    And portal rule "void with third-party coupons"
    When fixture.json is planned with CreateBuyPlan
    Then pay now R$ 1,900.00, cashback R$ 50.00, real total R$ 1,850.00

  Scenario: One portal per order, the source's own program stacks
    Given a Kabum order subtotal R$ 2,000.00 PIX
    And Kabum cashback 3% cap R$ 50.00 min R$ 500.00
    And Kabum portal "Cuponomia" cashback 5%
    And Kabum own cashback program 1%
    When fixture.json is planned with CreateBuyPlan
    Then the Kabum order earns R$ 100.00 from Cuponomia and R$ 20.00 from Kabum
    And pay now R$ 2,000.00, cashback R$ 120.00, real total R$ 1,880.00
