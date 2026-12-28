Feature: Plan versions and automatic re-planning of purchase lists

  Background:
    Given it is 12:00 on 28 December 2026

  Scenario: A material fall in price makes version 2 and supersedes version 1 (issue scenario 1)
    Given a Kabum listing "cpu-k" of "cpu" at 5930.09 seen 30 minutes ago
    And a Pichau listing "gpu-p" of "gpu" at 3869.91 seen 30 minutes ago
    And the purchase list "Upgrade" for "cpu" and "gpu" is planned
    And the list "Upgrade" is marked to buy
    Then the Current plan of "Upgrade" is version 1 with real total 9800.00
    When the 14:00 run finds Pichau listing "gpu-p" at 3599.90
    Then the run created version 2 of "Upgrade" with reasons "total_changed"
    And version 1 of "Upgrade" is superseded with real total 9800.00
    And version 2 of "Upgrade" is current with real total 9529.99
    And "Upgrade" has 2 plans
    And a "plan_version" alert is open for "Upgrade" version 2 from 1 with reasons "total_changed"
    And the plan_version alert of "Upgrade" version 2 has real totals 9800.00 and 9529.99

  Scenario: A small change with the same orders valid makes no new version and no alert (issue scenario 2)
    Given a Kabum listing "cpu-k" of "cpu" at 5930.09 seen 30 minutes ago
    And a Pichau listing "gpu-p" of "gpu" at 3869.91 seen 30 minutes ago
    And the purchase list "Upgrade" for "cpu" and "gpu" is planned
    And the list "Upgrade" is marked to buy
    When the 14:00 run finds Kabum listing "cpu-k" at 5920.09
    Then the run created no new version of "Upgrade" and points at version 1 costing 9800.00
    And "Upgrade" has 1 plans
    And the list "Upgrade" has 0 alerts of type "plan_version"

  Scenario: A chosen offer out of stock makes a new version even when the total rises (issue scenario 3)
    Given a Kabum listing "cpu-k" of "cpu" at 5930.09 seen 30 minutes ago
    And a Terabyte listing "cpu-t" of "cpu" at 5950.00 seen 30 minutes ago
    And a Pichau listing "gpu-p" of "gpu" at 3869.91 seen 30 minutes ago
    And the purchase list "Upgrade" for "cpu" and "gpu" is planned
    And the list "Upgrade" is marked to buy
    When the 14:00 run finds Kabum listing "cpu-k" out of stock
    Then the run created version 2 of "Upgrade" with reasons "offer_invalidated"
    And version 2 of "Upgrade" is current with real total 9819.91
    And the list "Upgrade" has 1 alerts of type "plan_version"

  Scenario: Offers 3 hours old are read again before a purchase list is planned (issue scenario 4)
    Given a Kabum listing "cpu-k" of "cpu" at 6000.00 seen 180 minutes ago
    And a Pichau listing "gpu-p" of "gpu" at 4000.00 seen 180 minutes ago
    And a Kabum listing "ssd-k" of "ssd" at 500.00 seen 20 minutes ago
    And the listing "cpu-k" now costs 5930.09 when read again
    And the listing "gpu-p" now costs 3869.91 when read again
    When the purchase list "Upgrade" for "cpu", "gpu" and "ssd" is planned
    Then the collection read again exactly the listings "cpu-k, gpu-p"
    And the Current plan of "Upgrade" is version 1 with real total 10300.00
    And the Current plan of "Upgrade" has a refresh note of no failed sources and no notice

  Scenario: A failed refresh still plans with offers younger than 24 hours and says so
    Given a Kabum listing "cpu-k" of "cpu" at 5930.09 seen 30 minutes ago
    And a Pichau listing "gpu-p" of "gpu" at 3869.91 seen 300 minutes ago
    And the refresh of the listing "gpu-p" fails
    When the purchase list "Upgrade" for "cpu" and "gpu" is planned
    Then the Current plan of "Upgrade" is version 1 with real total 9800.00
    And the Current plan of "Upgrade" failed to refresh "Pichau"
    And the notice of the Current plan of "Upgrade" is "Não foi possível atualizar Pichau; usadas ofertas com menos de 24 h"

  Scenario: A failed refresh never revives an offer older than 24 hours
    Given a Kabum listing "cpu-k" of "cpu" at 5930.09 seen 30 minutes ago
    And a Pichau listing "gpu-p" of "gpu" at 3869.91 seen 1800 minutes ago
    And the refresh of the listing "gpu-p" fails
    When the purchase list "Upgrade" for "cpu" and "gpu" is planned
    Then the Current plan of "Upgrade" is incomplete
    And the Current plan of "Upgrade" failed to refresh "Pichau"

  Scenario: A source that needs a human check is not touched and counts as failed
    Given a Kabum listing "cpu-k" of "cpu" at 5930.09 seen 30 minutes ago
    And a Pichau listing "gpu-p" of "gpu" at 3869.91 seen 300 minutes ago
    And Pichau needs a human check
    When the purchase list "Upgrade" for "cpu" and "gpu" is planned
    Then the collection read no listing again
    And the Current plan of "Upgrade" failed to refresh "Pichau"

  Scenario: A quote list never refreshes
    Given a Kabum listing "cpu-k" of "cpu" at 5930.09 seen 300 minutes ago
    When the quote list "Just looking" for "cpu" is planned
    Then the collection read no listing again
    And the Current plan of "Just looking" has no refresh note

  Scenario: An unmarked list keeps one plan per run
    Given a Kabum listing "cpu-k" of "cpu" at 5930.09 seen 30 minutes ago
    And the purchase list "Upgrade" for "cpu" is planned
    When the 14:00 run finds Kabum listing "cpu-k" at 5930.09
    And the 15:00 run finds Kabum listing "cpu-k" at 5930.09
    Then "Upgrade" has 3 plans
    And the list "Upgrade" has 0 alerts of type "plan_version"
    And the list "Upgrade" has 0 alerts of type "plan_ready"

  Scenario: A frozen list is refused by the re-plan
    Given a Kabum listing "cpu-k" of "cpu" at 5930.09 seen 30 minutes ago
    And the purchase list "Upgrade" for "cpu" is planned
    And the list "Upgrade" is marked to buy
    And order 1 of "Upgrade" is recorded as bought for 5930.09
    When the 14:00 run finds Kabum listing "cpu-k" at 4000.00
    Then the re-plan of "Upgrade" was refused as frozen
    And "Upgrade" has 1 plans

  Scenario: A deadline that turns false makes a version and an alert, cleared when a later version meets it
    Given Pichau needs 30 business days to deliver
    And a Kabum listing "cpu-k" of "cpu" at 1000.00 seen 30 minutes ago
    And a Pichau listing "cpu-p" of "cpu" at 1200.00 seen 30 minutes ago
    And the purchase list "Upgrade" due by 15 January 2027 for "cpu" is planned
    And the list "Upgrade" is marked to buy
    Then the Current plan of "Upgrade" meets its deadline
    When the 14:00 run finds Kabum listing "cpu-k" out of stock
    Then the run created version 2 of "Upgrade" with reasons "total_changed, offer_invalidated, deadline_changed"
    And the Current plan of "Upgrade" misses its deadline
    And the list "Upgrade" has 1 open alerts of type "deadline_not_met"
    When the 15:00 run finds Kabum listing "cpu-k" at 1100.00
    Then the run created version 3 of "Upgrade" with reasons "total_changed, deadline_changed"
    And the Current plan of "Upgrade" meets its deadline
    And the list "Upgrade" has 0 open alerts of type "deadline_not_met"
    And the list "Upgrade" has 1 alerts of type "deadline_not_met"

  Scenario: A coupon that expires makes a new version
    Given a Kabum listing "cpu-k" of "cpu" at 5930.09 seen 30 minutes ago
    And the verified coupon "TATU10" of 10.00 at Kabum expiring at 18:00
    And the purchase list "Upgrade" for "cpu" is planned
    And the list "Upgrade" is marked to buy
    Then the Current plan of "Upgrade" is version 1 with real total 5920.09
    When the 19:00 run finds Kabum listing "cpu-k" at 5930.09
    Then the run created version 2 of "Upgrade" with reasons "coupon_invalidated"

  Scenario: Marking a list raises "new plan ready" once
    Given a Kabum listing "cpu-k" of "cpu" at 5930.09 seen 30 minutes ago
    And the purchase list "Upgrade" for "cpu" is planned
    When the list "Upgrade" is marked to buy
    And the list "Upgrade" is marked to buy
    Then the list "Upgrade" has 1 alerts of type "plan_ready"
    And the plan_ready alert of "Upgrade" is titled "New plan ready: Upgrade"

  Scenario: A plan that stays incomplete raises once and clears when it becomes complete
    Given a Kabum listing "cpu-k" of "cpu" at 5930.09 seen 30 minutes ago
    And a Pichau listing "gpu-p" of "gpu" at 3869.91 seen 30 minutes ago with stock 0
    And the purchase list "Upgrade" for "cpu" and "gpu" is planned
    And the list "Upgrade" is marked to buy
    Then the list "Upgrade" has 1 open alerts of type "plan_incomplete"
    When the 14:00 run finds Kabum listing "cpu-k" at 5930.09
    And the 15:00 run finds Kabum listing "cpu-k" at 5930.09
    Then the list "Upgrade" has 1 alerts of type "plan_incomplete"
    When the 16:00 run finds Pichau listing "gpu-p" at 3869.91
    Then the run created version 2 of "Upgrade" with reasons "total_changed, completeness_changed"
    And the list "Upgrade" has 0 open alerts of type "plan_incomplete"
