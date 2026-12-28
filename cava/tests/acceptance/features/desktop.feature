Feature: Desktop window: plan a pasted list and record what was bought, without a display

  Background:
    Given the clock is 28/12/2026 14:30

  Scenario: Plan a pasted list of 8 lines with a deadline
    Given the pasted list has 8 lines of quantity 3
    And the deadline field says "15/01/2027"
    And the planner will answer with a plan of 2 orders that misses the deadline by 5 days
    When Victor clicks "Planejar"
    Then the requests sent were ReadShoppingList, CreateBuyPlan and GetPlan in that order
    And the plan was created with 8 lines of quantity 3 and the deadline 15/01/2027
    And the window state is "plan_ready"
    And the plan screen shows 2 source orders
    And the plan screen shows pay now "R$ 18.432,10", cashback "R$ 410,00" and real total "R$ 18.022,10"
    And the plan screen shows the deadline status "Prazo 15/01/2027: não cumprido"
    And the plan screen shows the late item "SSD x2: chega em 20/01/2027 (5 dias de atraso)"
    And the plan screen shows the data age "Dados de 20/12/2026 14:00"
    And the plan screen shows both savings

  Scenario: An invalid deadline sends nothing
    Given the pasted list has 8 lines of quantity 3
    And the deadline field says "31/02/2027"
    When Victor clicks "Planejar"
    Then no request was sent
    And the window state is "error" with the message "Prazo inválido. Use dd/mm/aaaa."

  Scenario: Record order 1 from the plan screen and see the deviation
    Given the plan screen is open on a plan whose order 1 is planned at R$ 4.196,70
    When Victor marks order 1 as bought paying "4.230,00"
    Then the requests sent were MarkListToBuy, RecordPurchase and GetPurchaseStatus in that order
    And order 1 shows "Comprado: R$ 4.230,00 (previsto R$ 4.196,70)"
    And order 1 shows "Desvio: +R$ 33,30 (+0,8%)"
    And order 1 offers no buy button
    And order 2 still offers the buy button

  Scenario: A malformed amount keeps the dialog open
    Given the plan screen is open on a plan whose order 1 is planned at R$ 4.196,70
    When Victor marks order 1 as bought paying "4230.50"
    Then no request was sent
    And the dialog stays open with "Valor inválido. Use o formato R$ 1.234,56."
