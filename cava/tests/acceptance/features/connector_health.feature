Feature: Connector health

  Scenario: Zero results after a layout change (US-COL-2)
    Given Pichau has 50 open listings and its last run gave 48 results
    And Kabum and Terabyte have 1 open listing each
    And no Pichau page can be read any more
    When every source is collected again
    Then the Pichau run fails with 0 results
    And Pichau is failing because of "run_failed", since this run
    And a plan can use no offer of Pichau
    And Kabum is healthy and a plan can use 1 offer of it
    And Terabyte is healthy and a plan can use 1 offer of it

  Scenario: A completed run without results after one with results
    Given Pichau has 2 open listings
    And the search of Pichau finds nothing and both pages are gone
    When every source is searched again
    Then the Pichau run completes with 0 results
    And Pichau is failing because of "no_results", since this run

  Scenario: Single 10x outlier (US-MON-1)
    Given Terabyte "RTX 4070 Super" has the last valid price 4299.90
    When a run reads 429.99
    Then the snapshot of 429.99 is stored as suspect
    And the run reports 1 suspect snapshot
    And Terabyte is healthy and a plan can use 1 offer of it
    And the usable offer of Terabyte has the price 4299.90, seen 3 h ago
    When a run reads 429.99
    Then the snapshot of 429.99 is stored as suspect
    And the usable offer of Terabyte has the price 4299.90, seen 6 h ago
    When a run reads 4199.90
    Then the snapshot of 4199.90 is stored as valid
    And Terabyte is healthy and a plan can use 1 offer of it
    And the usable offer of Terabyte has the price 4199.90, seen 0 h ago

  Scenario: Captcha
    Given every source has recent offers
    And the search of Mercado Livre now leads to a human check
    When every source is searched again
    Then the Mercado Livre run fails as "human_check"
    And only the search page of Mercado Livre was loaded, once
    And Mercado Livre is blocked because of "human_check", since this run
    And a plan can use the 2 offers of Mercado Livre until they are 24 h old
    And the other three sources are healthy with 1 result each

  Scenario: Recovery
    Given Pichau has 2 open listings
    And no Pichau page can be read any more
    And every source is collected again
    And a plan can use no offer of Pichau
    When the pages of Pichau are normal again and every source is collected again
    Then Pichau is healthy and a plan can use 2 offers of it
    And the offers of Pichau were seen in this run

  Scenario: A source that becomes blocked while failing keeps its offers stale
    Given every source has recent offers
    And no Mercado Livre page can be read any more
    When every source is searched again
    Then Mercado Livre is failing because of "run_failed", since this run
    And a plan can use no offer of Mercado Livre
    When the search of Mercado Livre leads to a human check in two more runs
    Then Mercado Livre is blocked because of "human_check", since the run before
    And a plan can use no offer of Mercado Livre
    When the pages of Mercado Livre are normal again and every source is searched again
    Then Mercado Livre is healthy and a plan can use 2 offers of it
