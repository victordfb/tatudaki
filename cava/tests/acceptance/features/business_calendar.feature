Feature: Business days count national holidays

  Scenario: Business days skip Christmas
    Given the collection date Fri 18 Dec 2026
    When 7 business days are added
    Then the date is Wed 30 Dec 2026
