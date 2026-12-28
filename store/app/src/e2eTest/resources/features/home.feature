Feature: Storefront home page

  Scenario: a página inicial abre
    Given the store is running
    When I open "/"
    Then I see the layout title "TatuDaki"
    And no network request failed
