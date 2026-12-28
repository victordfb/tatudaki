Feature: Admin login and audit

  Scenario: an anonymous visitor is sent to the login page
    Given the store is running
    When I open "/admin"
    Then I am on the path "/admin/login"

  Scenario: a wrong password shows the same generic message for a known and an unknown user
    Given the store is running
    When I sign in as the admin with a wrong password
    Then I see the text "Usuário ou senha inválidos."
    And I am on the path "/admin/login"
    When I sign in as "ghost" with a wrong password
    Then I see the text "Usuário ou senha inválidos."

  Scenario: the admin signs in, sees the audit trail and signs out
    Given the store is running
    When I sign in as the admin
    Then I am on the path "/admin"
    And I see the text "Olá, admin"
    When I open "/admin/audit"
    Then I see the text "admin.login"
    When I open "/admin"
    And I press "Sair"
    Then I am on the path "/admin/login"
    And I see the text "Você saiu."
