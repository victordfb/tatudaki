Feature: Pay each source order with one payment method

  Scenario: Card-only item moved so the order can use PIX (US-BP-4)
    Given line "RTX 5070" qty 1
    And line "Cabo 12V-2x6" qty 1
    And Pichau sells "RTX 5070" at R$ 3,869.91 PIX / R$ 4,299.90 card
    And Pichau sells "Cabo 12V-2x6" card-only at R$ 49.90
    And Pichau has free shipping
    And Kabum sells "Cabo 12V-2x6" PIX-only at R$ 55.00
    And Kabum shipping is R$ 20.00, free from R$ 300.00
    When fixture.json is planned with CreateBuyPlan
    Then the Pichau order pays by pix with "RTX 5070" at R$ 3,869.91 and totals R$ 3,869.91
    And the Kabum order pays by pix with "Cabo 12V-2x6" at R$ 55.00 and totals R$ 75.00
    And the total is R$ 3,944.91

  Scenario: Listing PIX price beats source rule
    Given line "Placa-mãe B650" qty 1
    And Kabum rule "PIX 10%"
    And a Kabum listing card 1,099.90 showing PIX 956.91
    When fixture.json is planned with CreateBuyPlan
    Then the PIX unit price is 956.91

  Scenario: Source rule prices a listing without its own PIX price
    Given line "Placa-mãe B650" qty 1
    And Kabum rule "PIX 10%"
    And a Kabum listing card-only 1,099.90
    When fixture.json is planned with CreateBuyPlan
    Then the PIX unit price is 989.91

  Scenario: No PIX information
    Given line "SSD 1TB" qty 1
    And Kabum rule "PIX 10%"
    And a Terabyte listing card-only 899.00 and no Terabyte PIX rule
    When fixture.json is planned with CreateBuyPlan
    Then only card is allowed for it
