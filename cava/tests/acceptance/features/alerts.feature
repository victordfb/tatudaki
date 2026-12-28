Feature: Alerts

  Scenario: A source that stopped giving results raises one alert, once (issue scenario 1)
    Given Pichau gave results for 20 listings in its last healthy run
    And the Windows channel is working
    When Pichau returns 0 results in the next run
    Then the in-app list has 1 alert "Connector stopped working: Pichau" of type "connector_failing" for "pichau"
    And the Windows channel received 1 alert
    When Pichau returns 0 results again in the next run
    Then the in-app list has 1 alert "Connector stopped working: Pichau" of type "connector_failing" for "pichau"
    And the Windows channel received 1 alert

  Scenario: A human-verification page raises a blocked alert (issue scenario 2)
    Given the Windows channel is working
    When Mercado Livre shows a human-verification page in a run
    Then the in-app list has 1 alert "Mercado Livre needs a human check" of type "connector_blocked" for "mercado-livre"
    And the Windows channel received 1 alert

  Scenario: A broken Windows channel never hides the alert (issue scenario 3)
    Given Pichau gave results for 20 listings in its last healthy run
    And the Windows channel raises when it is asked to send
    And another channel is working
    When Pichau returns 0 results in the next run
    Then the in-app list has 1 alert "Connector stopped working: Pichau" of type "connector_failing" for "pichau"
    And the delivery of that alert by "windows" failed with "OSError"
    And the other channel received 1 alert

  Scenario: A source that fails, recovers and fails again raises two alerts
    Given Pichau gave results for 3 listings in its last healthy run
    And the Windows channel is working
    When Pichau returns 0 results in the next run
    And Pichau gives results again in the next run
    Then the only alert of the in-app list is cleared
    When Pichau returns 0 results in the next run
    Then the in-app list has 2 alerts of "Connector stopped working: Pichau", 1 of them open
    And the Windows channel received 2 alerts

  Scenario: A failing source that is then blocked swaps its alert
    Given Pichau gave results for 3 listings in its last healthy run
    And the Windows channel is working
    When Pichau returns 0 results in the next run
    And Pichau shows a human-verification page in the next run
    Then the in-app list has these open alerts
      | type              | subject | title                       |
      | connector_blocked | pichau  | Pichau needs a human check  |
    And the alert "Connector stopped working: Pichau" is cleared

  Scenario: The alert is not raised again after the application restarts
    Given Pichau gave results for 3 listings in its last healthy run
    And the Windows channel is working
    When Pichau returns 0 results in the next run
    And the application restarts
    And Pichau returns 0 results again in the next run
    Then the in-app list has 1 alert "Connector stopped working: Pichau" of type "connector_failing" for "pichau"
    And the Windows channel received 1 alert

  Scenario: An alert is seen once
    Given the Windows channel is working
    And Mercado Livre shows a human-verification page in a run
    When the alert is marked as seen
    Then the unseen alerts are none
    And the alert was seen at the instant it was marked
