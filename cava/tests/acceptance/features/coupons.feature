Feature: Apply coupons to source orders

  Scenario: Percent coupon limited by cap
    Given a Kabum order subtotal R$ 2,000.00 PIX
    And verified TATU10 10%, min R$ 1,500.00, cap R$ 100.00
    When fixture.json is planned with CreateBuyPlan
    Then the TATU10 discount is R$ 100.00
    And the total is R$ 1,900.00

  Scenario: Minimum not met
    Given a Kabum order subtotal R$ 1,400.00 PIX
    And verified TATU10 10%, min R$ 1,500.00, cap R$ 100.00
    When fixture.json is planned with CreateBuyPlan
    Then TATU10 is not applied
    And the total is R$ 1,400.00

  Scenario: Best of two non-stackable coupons
    Given a Kabum order subtotal R$ 2,000.00 PIX
    And verified TATU10 10%, cap R$ 150.00, non-stackable
    And verified BLACK100 R$ 100.00, min R$ 1,500.00, non-stackable
    When fixture.json is planned with CreateBuyPlan
    Then only TATU10 applies, discount R$ 150.00, pay now R$ 1,850.00

  Scenario: Expired coupon
    Given a Kabum order subtotal R$ 2,000.00 PIX
    And verified NATAL50 R$ 50.00, expires 19 Dec 2026 23:59
    When fixture.json is planned with CreateBuyPlan on 20 Dec 2026
    Then NATAL50 is not used
    And the total is R$ 2,000.00

  Scenario: Fixed coupon larger than eligible subtotal
    Given a Kabum order with "Cabo SATA" at R$ 150.00 PIX and "SSD 1TB" at R$ 500.00 PIX
    And verified FIXO200 R$ 200.00 on "Cabo SATA" only
    When fixture.json is planned with CreateBuyPlan
    Then the FIXO200 discount is R$ 150.00
    And the total is R$ 500.00

  Scenario: A single-use code is used once per plan
    Given line "SSD 1TB" qty 1
    And line "Cabo SATA" qty 1
    And Mercado Livre seller "Loja A" offers "SSD 1TB" by PIX at R$ 500.00, free shipping
    And Mercado Livre seller "Loja B" offers "Cabo SATA" by PIX at R$ 300.00, free shipping
    And single-use MELI50 R$ 50.00 for every Mercado Livre seller
    When fixture.json is planned with CreateBuyPlan
    Then MELI50 is applied to 1 order
    And the total is R$ 750.00

  Scenario: Coupon on the card price
    Given line "Placa-mãe B650" qty 1
    And a Kabum listing card 1,000.00 showing PIX 900.00
    And Kabum coupons apply to the card price
    And verified TATU10 10%, no minimum, no cap
    When fixture.json is planned with CreateBuyPlan
    Then the TATU10 discount is R$ 100.00
    And the total is R$ 800.00
