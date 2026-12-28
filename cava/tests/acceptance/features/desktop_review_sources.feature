Feature: Desktop: review queue and sources, without a display

  Background:
    Given the clock is 28/12/2026 14:30

  Scenario: Answer a review item
    Given the review queue holds MLB123 with the candidate P1 found by text at 92%
    When Victor answers "mesmo produto que P1" for MLB123
    Then the requests sent were AnswerReviewItem and ListReviewItems in that order
    And MLB123 was answered "same" with the product of P1
    And the queue no longer shows MLB123
    And the screen says "MLB123 vinculado a P1"

  Scenario: A stale answer refreshes the queue
    Given the review queue holds MLB123 with the candidate P1 found by EAN
    And the listing's codes changed so the answer will be refused as outdated
    When Victor answers "mesmo produto que P1" for MLB123
    Then the screen says "Os códigos do anúncio mudaram; a pergunta foi atualizada."
    And the queue was read again

  Scenario: An item without candidates offers only new and ignore
    Given the review queue holds MLB555 with no candidates
    Then the answers offered for MLB555 are "Produto novo" and "Ignorar anúncio"

  Scenario: Clear a captcha
    Given Mercado Livre is Blocked with the reason human check
    And its visible browser is closed
    And the next run of Mercado Livre will read 42 prices
    When Victor clicks "Abrir navegador" for Mercado Livre
    And Victor clicks "Executar agora" for Mercado Livre
    Then the browser was opened once for "mercado-livre"
    And the requests sent include CollectOffers for "mercado-livre" with the monitor's search texts
    And Mercado Livre shows "Saudável"
    And the row says "Concluída: 42 preços lidos"

  Scenario: The browser must be closed before a run
    Given Mercado Livre is Blocked with the reason human check
    And its visible browser is still open
    When Victor clicks "Executar agora" for Mercado Livre
    Then no CollectOffers was sent
    And the row says to close the browser

  Scenario: A run is refused while a monitoring run is going
    Given a monitoring run is running
    When Victor clicks "Executar agora" for Kabum
    Then no CollectOffers was sent

  Scenario: Add a manual coupon and verify it
    Given the sources are Kabum and Pichau
    When Victor adds a percent coupon "VERAO10" of 10 with cap "50,00" for Kabum expiring "31/12/2026"
    And Victor marks it as working at checkout
    Then AddCoupon and VerifyCoupon were sent with the operator "victor"
    And the coupon row shows "10% (teto R$ 50,00)" and "Verificado"

  Scenario: An invalid coupon sends nothing
    When Victor adds a percent coupon "X" of 150 for Kabum
    Then no request was sent
    And the screen says the percent must be between 0 and 100

  Scenario: Add a cashback rule and switch the provider off
    Given the sources are Kabum and Pichau
    When Victor adds a portal rule for Kabum with provider "Méliuz" at 3,5 percent
    And Victor switches "Méliuz" off
    Then the rule row shows "Méliuz" and "Desligado"
