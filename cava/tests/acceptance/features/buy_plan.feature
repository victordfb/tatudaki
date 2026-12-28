Feature: Plan a shopping list from a fixture file

  Scenario: Per-CPF limit forces a split (US-BP-2)
    Given line "Ryzen 5 7600" qty 3
    And Kabum offers it at R$ 1,049.00 with "limite de 2 por CPF", shipping R$ 0.00
    And Pichau offers it at R$ 1,079.00 with stock 10, shipping R$ 0.00
    When fixture.json is planned with CreateBuyPlan
    Then 2 units come from Kabum and 1 from Pichau, and the total is R$ 3,177.00

  Scenario: Shipping paid once per order
    Given two lines both cheapest at Kabum with shipping R$ 25.00
    Then the plan has one Kabum order with shipping R$ 25.00

  Scenario: Plan is persisted
    When a plan is created
    Then the ListPlans query returns it with its total and creation time

  Scenario: A plan from a fixture has no listings awaiting review
    When a plan is created
    Then the plan shows 0 listings awaiting review and no notice
