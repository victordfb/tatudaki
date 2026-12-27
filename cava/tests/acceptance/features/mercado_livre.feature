Feature: Mercado Livre connector

  Scenario: The same product from two sellers gives two offers
    Given "Ryzen 5 7600" is sold on Mercado Livre by "ABC" at R$ 1,020.00 and by "XYZ" at R$ 1,035.00
    When Mercado Livre is searched
    Then there are 2 open listings, one per seller, with one snapshot each
    And "ABC" has the card price 1020.00 and "XYZ" has the card price 1035.00
    And their planning offers belong to the order groups "Mercado Livre · ABC" and "Mercado Livre · XYZ"

  Scenario: An offer without a condition is unknown and serves only lines that allow used items
    Given a product whose only offer does not state its condition
    When Mercado Livre is searched
    Then its listing has the condition "unknown"
    And its planning offer serves a line that allows used items and not a line for new items only

  Scenario: Only the five cheapest new sellers are collected
    Given a product with 9 new offers out of price order and a cheaper used one
    When Mercado Livre is searched
    Then the listings collected cost 1010.00, 1020.00, 1030.00, 1040.00 and 1050.00

  Scenario: The same item in the catalog and on its own page is one listing
    Given a search that finds the same item in the catalog and on its own page
    When Mercado Livre is searched
    Then there is 1 open listing, with 1 snapshot

  Scenario: A seller that leaves the list is closed, and reopened when it comes back
    Given the listings of "ABC" and "XYZ" are open
    And "XYZ" no longer offers the product
    When Mercado Livre is collected again
    Then the listing of "XYZ" is closed and keeps its snapshot
    And the listing of "ABC" is open with 2 snapshots
    When "XYZ" offers the product again and Mercado Livre is searched
    Then the listing of "XYZ" is open again, with 2 snapshots

  Scenario: An item that moves to another seller becomes another listing
    Given the listings of "ABC" and "XYZ" are open
    And the item of "XYZ" now belongs to "NEW"
    When Mercado Livre is collected again
    Then the listing of "XYZ" is closed and keeps its snapshot
    And the same item is an open listing of "NEW"

  Scenario: A listing that leaves the top five is still refreshed
    Given a product with 5 open listings
    And five new sellers are now cheaper than all of them
    When Mercado Livre is searched
    Then the run completes with 10 snapshots and 0 failed reads
    And the sellers page was read once

  Scenario: One damaged sellers page does not end the run
    Given a product with 5 open listings
    And another product with 1 open listing
    And the sellers page of the first product is damaged
    When Mercado Livre is collected again
    Then the run completes with 1 snapshot and 5 failed reads
    And the sellers page was read once
    And all 6 listings are still open

  Scenario: Three different damaged pages in a row end the run
    Given 4 products with 1 open listing each
    And the sellers pages of the first 3 are damaged
    When Mercado Livre is collected again
    Then the run fails as "unreadable" with 3 failed reads
    And the fourth sellers page was not read

  Scenario: Only the public data of a seller is stored
    Given sellers whose data also has a city, contacts and a sales history
    When Mercado Livre is searched and then collected again
    Then the database has the id, the name and the reputation of each seller
    And the other seller data is in no table and no log

  Scenario: The other sources complete when Mercado Livre fails completely
    Given Mercado Livre answers every address with a human check
    When Kabum, Pichau, Terabyte and Mercado Livre are searched
    Then the run fails as "unreadable" with 1 failed read
    And the other three runs complete with 1 snapshot each
