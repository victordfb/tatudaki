Feature: Requests are dispatched through the mediator port

  Scenario: Mediator routes a query
    Given a handler registered for PingQuery
    When PingQuery is dispatched through the mediator port
    Then the result is Ok("pong")

  Scenario: Missing handler is a value, not an exception
    When a command with no registered handler is dispatched
    Then the mediator returns Err(NoHandlerRegistered) naming the command type
