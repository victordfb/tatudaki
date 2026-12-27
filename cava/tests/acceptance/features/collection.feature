Feature: Offer collection

  Scenario: A new price adds a snapshot and keeps the earlier one (US-COL-1)
    Given "Kabum / Ryzen 5 7600" was seen at 08:00 with card R$ 1,099.90 and PIX R$ 989.91
    When the 11:00 run sees card R$ 1,049.90 and PIX R$ 944.91
    Then "Kabum / Ryzen 5 7600" has 2 snapshots
    And its 08:00 snapshot still has card R$ 1,099.90 and PIX R$ 989.91
    And its 11:00 snapshot still has card R$ 1,049.90 and PIX R$ 944.91
    And every snapshot is in Sao Paulo time, names its run and is not suspect

  Scenario: A listing whose page is gone is closed and keeps its history
    Given "Terabyte / Ryzen 5 7600" is open with 37 snapshots
    When a run finds its page gone
    Then "Terabyte / Ryzen 5 7600" is closed
    And its 37 snapshots are unchanged

  Scenario: One broken source does not stop the others (US-COL-3)
    Given the sources Kabum, Terabyte and Pichau each sell "Ryzen 5 7600"
    And the Terabyte connector raises a timeout
    When the offers are collected
    Then the command succeeds
    And the runs of Kabum and Pichau complete with 1 snapshot each
    And the run of Terabyte is stored as failed with its error and finish time
    And the text of the page quoted by the error is not in the database

  Scenario: Pages of one source are read at least 3 seconds apart
    Given 5 pages of one source
    When they are read politely
    Then no two loads are less than 3 seconds apart

  Scenario Outline: An out-of-stock page is recorded and the listing stays open
    Given "Kabum / Ryzen 5 7600" was seen at 08:00 with card R$ 1,099.90 and PIX R$ 989.91
    When the 11:00 run finds it out of stock <price>
    Then "Kabum / Ryzen 5 7600" has 2 snapshots
    And its 11:00 snapshot has stock 0
    And "Kabum / Ryzen 5 7600" is open

    Examples:
      | price           |
      | with a price    |
      | without a price |

  Scenario: A closed listing found again by a search is reopened with its history
    Given "Terabyte / Ryzen 5 7600" is open with 37 snapshots
    And a run finds its page gone
    And a run without searches does not read it again
    When a search finds it again
    Then "Terabyte / Ryzen 5 7600" is open
    And it has its 37 old snapshots and a new one

  Scenario: One bad page does not end a run
    Given Kabum has the open listings "A", "B" and "C"
    And the page of "B" times out
    When the offers are collected
    Then the run of Kabum completes with 1 failed read and 2 snapshots
    And "A" and "C" have a new snapshot and "B" does not
