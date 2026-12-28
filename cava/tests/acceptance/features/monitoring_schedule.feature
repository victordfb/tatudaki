Feature: Scheduled monitoring runs

  Scenario: A source that times out does not stop the others
    Given the products "SSD 1TB NVMe X"
    And "SSD 1TB NVMe X" is watched
    And the last completed run began on 2026-12-27 at 08:00
    And on 2026-12-27 at 11:00 the sources will show
      | source        | shows          | card   |
      | Kabum         | SSD 1TB NVMe X | 299.90 |
      | Pichau        | SSD 1TB NVMe X | 289.90 |
      | Mercado Livre | SSD 1TB NVMe X | 309.90 |
    And Terabyte times out
    When the schedule ticks on 2026-12-27 at 11:00:10
    And the run in progress finishes
    Then the latest run is "partially_failed", triggered as "scheduled" and due on 2026-12-27 at 11:00
    And the latest run has these source results
      | source        | status    | failure | snapshots |
      | Kabum         | completed |         | 1         |
      | Pichau        | completed |         | 1         |
      | Terabyte      | failed    | timeout | 0         |
      | Mercado Livre | completed |         | 1         |
    And the offers of Kabum, Pichau and Mercado Livre are stored, and Terabyte has none

  Scenario: A connector that crashes is a failed source and nothing more
    Given the products "SSD 1TB NVMe X"
    And "SSD 1TB NVMe X" is watched
    And the last completed run began on 2026-12-27 at 08:00
    And on 2026-12-27 at 11:00 the sources will show
      | source | shows          | card   |
      | Kabum  | SSD 1TB NVMe X | 299.90 |
    And Pichau crashes
    When the schedule ticks on 2026-12-27 at 11:00:10
    And the run in progress finishes
    Then the latest run is "partially_failed", triggered as "scheduled" and due on 2026-12-27 at 11:00
    And the source "Pichau" of the latest run failed with "unexpected"
    And the source "Kabum" of the latest run completed with 1 snapshot

  Scenario: The app starts after the PC was off
    Given the products "SSD 1TB NVMe X"
    And "SSD 1TB NVMe X" is watched
    And the last completed run began on 2026-12-27 at 11:00
    When the app starts on 2026-12-27 at 15:30
    Then exactly 1 run started, triggered as "catch_up"
    When the run in progress finishes
    And the schedule ticks on 2026-12-27 at 15:30:30
    Then no run started
    When the schedule ticks on 2026-12-27 at 17:00:10
    Then exactly 1 run started, triggered as "scheduled" and due on 2026-12-27 at 17:00
    And the history has 3 runs

  Scenario: The app starts in the morning after the last run of the day
    Given the last completed run began on 2026-12-26 at 20:00
    When the app starts on 2026-12-27 at 07:00
    Then no run started
    And the history has 1 run

  Scenario: The very first start catches up
    When the app starts on 2026-12-27 at 09:00
    Then exactly 1 run started, triggered as "catch_up"

  Scenario: Several slots pending in one tick are one run
    Given the last completed run began on 2026-12-27 at 11:00
    When the schedule ticks on 2026-12-27 at 17:10:00
    Then exactly 1 run started, triggered as "catch_up"
    And the history has 2 runs

  Scenario: A run still going when the next one is due makes it skipped
    Given the products "SSD 1TB NVMe X"
    And "SSD 1TB NVMe X" is watched
    And the last completed run began on 2026-12-27 at 11:00
    When the schedule ticks on 2026-12-27 at 14:00:10
    And the schedule ticks on 2026-12-27 at 17:00:10
    Then the latest run is "skipped" because of "overlap", due on 2026-12-27 at 17:00, with no start and no results
    And the run due on 2026-12-27 at 14:00 is still "running"
    When the run in progress finishes
    And the schedule ticks on 2026-12-27 at 17:30:00
    Then no run started
    And the history has 3 runs
    And the run due on 2026-12-27 at 14:00 is "completed"

  Scenario: A manual run while another is going is skipped
    Given the last completed run began on 2026-12-27 at 11:00
    When the schedule ticks on 2026-12-27 at 14:00:10
    And someone asks for a run now on 2026-12-27 at 14:20
    Then the latest run is "skipped" because of "overlap", due on 2026-12-27 at 14:20, with no start and no results
    And the latest run was triggered as "manual"

  Scenario: Every source failing fails the run and re-optimizes nothing
    Given the products "SSD 1TB NVMe X"
    And "SSD 1TB NVMe X" is watched
    And a saved list "Upgrade" asks for "SSD 1TB NVMe X"
    And the last completed run began on 2026-12-27 at 08:00
    And Kabum, Pichau, Terabyte and Mercado Livre time out
    When the schedule ticks on 2026-12-27 at 11:00:10
    And the run in progress finishes
    Then the latest run is "failed", triggered as "scheduled" and due on 2026-12-27 at 11:00
    And the latest run has 4 failed source results
    And no list was re-optimized
    And the history has 2 runs

  Scenario: A list is re-optimized with the data of its own run and a failing list does not stop the next
    Given the products "SSD 1TB NVMe X, Placa B"
    And Mercado Livre has no shipping rate
    And a saved list "Broken" asks for "Placa B"
    And a saved list "Upgrade" asks for "SSD 1TB NVMe X"
    And the sources were collected on 2026-12-27 at 08:00 and show
      | source | shows          | card   |
      | Kabum  | SSD 1TB NVMe X | 349.90 |
    And the last completed run began on 2026-12-27 at 08:00
    And on 2026-12-27 at 11:00 the sources will show
      | source        | shows          | card   |
      | Kabum         | SSD 1TB NVMe X | 299.90 |
      | Mercado Livre | Placa B        | 150.00 |
    When the schedule ticks on 2026-12-27 at 11:00:10
    And the run in progress finishes
    Then the latest run is "partially_failed", triggered as "scheduled" and due on 2026-12-27 at 11:00
    And the lists of the latest run are
      | list    | outcome   | failure               |
      | Broken  | failed    | missing_shipping_fees |
      | Upgrade | replanned |                       |
    And the new plan of "Upgrade" buys "SSD 1TB NVMe X" at 299.90
    And the saved lists are unchanged and "Upgrade" has 1 plan

  Scenario: A run searches every product in scope once and no other
    Given the products "SSD 1TB NVMe X, Fonte 650W, Cooler Z, Placa B, Memoria 16GB, Gabinete Y"
    And "SSD 1TB NVMe X" is watched
    And "Fonte 650W" is watched
    And a saved list "Upgrade" asks for "Fonte 650W, Cooler Z, Placa B"
    And "Memoria 16GB" is on an open purchase list
    And the last completed run began on 2026-12-27 at 08:00
    When the schedule ticks on 2026-12-27 at 11:00:10
    And the run in progress finishes
    Then every source was searched exactly once for "SSD 1TB NVMe X, Fonte 650W, Cooler Z, Placa B, Memoria 16GB"
    And no source was searched for "Gabinete Y"
    And the latest run is "completed", triggered as "scheduled" and due on 2026-12-27 at 11:00

  Scenario: With nothing to watch the run completes without collecting
    Given the last completed run began on 2026-12-27 at 08:00
    When the schedule ticks on 2026-12-27 at 11:00:10
    And the run in progress finishes
    Then the latest run is "completed", triggered as "scheduled" and due on 2026-12-27 at 11:00
    And the latest run has no source results
    And no source was searched

  Scenario: The history is never deleted
    Given the products "SSD 1TB NVMe X"
    And "SSD 1TB NVMe X" is watched
    And a saved list "Upgrade" asks for "SSD 1TB NVMe X"
    And the last completed run began on 2026-12-27 at 11:00
    When the schedule ticks on 2026-12-27 at 14:00:10
    And someone asks for a run now on 2026-12-27 at 14:20
    And the run in progress finishes
    Then the database refuses to delete from every monitoring history table
    And the database refuses to change the finished run due on 2026-12-27 at 14:00
    And the history lists 3 runs, the skipped one included, newest first

  Scenario: An app that died during a run does not leave it running
    Given the last completed run began on 2026-12-27 at 08:00
    And a run due on 2026-12-27 at 11:00 was left running
    When the app starts on 2026-12-27 at 12:00
    Then the run due on 2026-12-27 at 11:00 is "failed" with the failure "interrupted"
    And the history has 3 runs
