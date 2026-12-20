Feature: Architecture rules are enforced by import-linter

  Scenario: Layer violation fails CI
    Given a module in cava.core.planning.domain imports sqlite3
    When CI runs
    Then import-linter fails naming the broken contract
