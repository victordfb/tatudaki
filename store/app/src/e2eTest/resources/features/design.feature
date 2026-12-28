Feature: Design system mockups (dev profile)

  Background:
    Given the store is running

  Scenario Outline: <name> at <width> px has no accessibility violations and stays same-origin
    When I open the design page "<path>" at <width> px wide
    Then axe finds no accessibility violations
    And every request of the page was same-origin
    And I save a screenshot named "<name>"

    Examples:
      | path               | name       | width |
      | /design            | index      | 1280  |
      | /design            | index      | 375   |
      | /design/home       | home       | 1280  |
      | /design/home       | home       | 375   |
      | /design/product    | product    | 1280  |
      | /design/product    | product    | 375   |
      | /design/checkout   | checkout   | 1280  |
      | /design/checkout   | checkout   | 375   |
      | /design/components | components | 1280  |
      | /design/components | components | 375   |
      | /design/admin      | admin      | 1280  |
      | /design/admin      | admin      | 375   |

  Scenario: the first visit CEP prompt is reachable by keyboard and Escape closes it
    When I open the design page "/design/home" at 1280 px wide
    Then the CEP prompt is visible
    When I press Tab until the focus is inside the CEP prompt
    And I press Escape
    Then the CEP prompt is hidden
    And the focus is on the element "cep-indicator"

  Scenario: the dismiss button closes the prompt and returns the focus to the indicator
    When I open the design page "/design/home" at 375 px wide
    And I press Tab until the focus is inside the CEP prompt
    And I activate the button "Agora não" with the keyboard
    Then the CEP prompt is hidden
    And the focus is on the element "cep-indicator"

  Scenario: the indicator reopens the prompt
    When I open the design page "/design/home" at 1280 px wide
    And I press Tab until the focus is inside the CEP prompt
    And I press Escape
    And I click the CEP indicator
    Then the CEP prompt is visible
    And the focus is on the element "cep-prompt-field"

  Scenario: the deadline checkbox is focusable, unticked and Space ticks it
    When I open the design page "/design/checkout" at 1280 px wide
    Then the checkbox "deadline-ack" is not ticked
    When I press Tab until the focus is on the element "deadline-ack"
    Then the checkbox "deadline-ack" is not ticked
    When I press Space
    Then the checkbox "deadline-ack" is ticked
