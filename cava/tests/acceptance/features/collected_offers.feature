Feature: Planning from collected data

  Scenario: Stale offer
    Given products "SSD 1TB NVMe X"
    When the sources are collected on 2026-12-19 09:00 and show
      | source | shows          | card   |
      | Pichau | SSD 1TB NVMe X | 299.90 |
    And a plan is made on 2026-12-20 10:00 for 1 "SSD 1TB NVMe X"
    Then the plan buys nothing and "SSD 1TB NVMe X" is unfulfillable because of "only_stale_offers"
    When a plan that includes stale offers is made on 2026-12-20 10:00 for 1 "SSD 1TB NVMe X"
    Then the plan buys
      | order  | item           | units | price  | shipping |
      | Pichau | SSD 1TB NVMe X | 1     | 299.90 | 0.00     |
    And the plan is flagged as using stale data, as of 2026-12-19 09:00

  Scenario: A stale offer is left out for a dearer recent one
    Given products "SSD 1TB NVMe X"
    When the sources are collected on 2026-12-19 09:00 and show
      | source | shows          | card   |
      | Pichau | SSD 1TB NVMe X | 299.90 |
    And the sources are collected on 2026-12-20 09:00 and show
      | source | shows          | card   |
      | Kabum  | SSD 1TB NVMe X | 349.90 |
    And a plan is made on 2026-12-20 10:00 for 1 "SSD 1TB NVMe X"
    Then the plan buys
      | order | item           | units | price  | shipping |
      | Kabum | SSD 1TB NVMe X | 1     | 349.90 | 0.00     |
    And the plan uses no stale data, as of 2026-12-20 09:00

  Scenario: The latest snapshot is suspect
    Given products "SSD 1TB NVMe X"
    When the sources are collected on 2026-12-20 06:00 and show
      | source | shows          | card   | stock |
      | Pichau | SSD 1TB NVMe X | 299.90 | 2     |
    And the sources are collected on 2026-12-20 09:00 and show
      | source | shows          | card  | stock |
      | Pichau | SSD 1TB NVMe X | 29.99 | 9     |
    Then the last collection stored 1 suspect snapshot
    When a plan is made on 2026-12-20 10:00 for 2 "SSD 1TB NVMe X"
    Then the plan buys
      | order  | item           | units | price  | shipping |
      | Pichau | SSD 1TB NVMe X | 2     | 299.90 | 0.00     |
    And the plan uses no stale data, as of 2026-12-20 06:00
    When a plan is made on 2026-12-20 10:00 for 3 "SSD 1TB NVMe X"
    Then the plan buys nothing and "SSD 1TB NVMe X" is unfulfillable because of "insufficient_stock"
    When a plan is made on 2026-12-21 06:01 for 1 "SSD 1TB NVMe X"
    Then the plan buys nothing and "SSD 1TB NVMe X" is unfulfillable because of "only_stale_offers"

  Scenario: Listings awaiting review
    Given products "Ryzen 5 7600, Ryzen 7 7700"
    When the sources are collected on 2026-12-20 09:00 and show
      | source        | seller | shows        | MPN of       | card    |
      | Kabum         |        | Ryzen 5 7600 |              | 1100.00 |
      | Mercado Livre | Loja A | Ryzen 5 7600 | Ryzen 7 7700 | 900.00  |
      | Mercado Livre | Loja B | Ryzen 5 7600 | Ryzen 7 7700 | 910.00  |
    And a plan is made on 2026-12-20 10:00 for 1 "Ryzen 5 7600"
    Then the plan shows 2 listings awaiting review, as "2 anúncios aguardando revisão"
    And the plan buys
      | order | item         | units | price   | shipping |
      | Kabum | Ryzen 5 7600 | 1     | 1100.00 | 0.00     |
    When the sources are collected on 2026-12-20 11:00 and show
      | source        | seller | shows        | MPN of       | card   |
      | Mercado Livre | Loja A | Ryzen 5 7600 | Ryzen 5 7600 | 900.00 |
      | Mercado Livre | Loja B | Ryzen 5 7600 | Ryzen 7 7700 | 910.00 |
    And the app is closed and opened again
    Then the plan shows 2 listings awaiting review, as "2 anúncios aguardando revisão"
    When a plan is made on 2026-12-20 12:00 for 1 "Ryzen 5 7600"
    Then the plan shows 1 listing awaiting review, as "1 anúncio aguardando revisão"

  Scenario: The review count is saved when nothing can be bought, and is 0 without conflicts
    Given products "Ryzen 5 7600, Ryzen 7 7700, SSD"
    When the sources are collected on 2026-12-20 09:00 and show
      | source        | seller | shows        | MPN of       | card   |
      | Mercado Livre | Loja A | Ryzen 5 7600 | Ryzen 7 7700 | 900.00 |
    And a plan is made on 2026-12-20 10:00 for 1 "Ryzen 7 7700"
    Then the plan buys nothing and "Ryzen 7 7700" is unfulfillable because of "no_offers"
    And the plan shows 1 listing awaiting review, as "1 anúncio aguardando revisão"
    When a plan is made on 2026-12-20 10:00 for 1 "SSD"
    Then the plan shows no listing awaiting review

  Scenario: A plan from two sources, one of them with two sellers
    Given products "SSD, Cabo SATA, Fan"
    And shipping costs 25.00 at Kabum, free from 200.00
    And shipping costs 19.90 at Mercado Livre
    When the sources are collected on 2026-12-20 09:00 and show
      | source        | seller | shows     | card   | pix    |
      | Kabum         |        | SSD       | 300.00 | 270.00 |
      | Mercado Livre | Loja A | Cabo SATA | 30.00  |        |
      | Mercado Livre | Loja B | Fan       | 40.00  |        |
    And a plan is made on 2026-12-20 10:00 for 1 "SSD", 1 "Cabo SATA", 1 "Fan"
    Then the plan buys
      | order                  | item      | units | price  | shipping |
      | Kabum                  | SSD       | 1     | 270.00 | 0.00     |
      | Mercado Livre · Loja A | Cabo SATA | 1     | 30.00  | 19.90    |
      | Mercado Livre · Loja B | Fan       | 1     | 40.00  | 19.90    |
    And the plan is complete and costs 379.80
    And every item leads back to its listing

  Scenario: Two sellers with the same name pay two fees
    Given products "SSD"
    And shipping costs 10.00 at Mercado Livre
    When the sources are collected on 2026-12-20 09:00 and show
      | source        | seller       | shows | card   | limit |
      | Mercado Livre | Loja X (123) | SSD   | 100.00 | 1     |
      | Mercado Livre | Loja X (456) | SSD   | 101.00 | 1     |
    And a plan is made on 2026-12-20 10:00 for 2 "SSD"
    Then the plan buys
      | order                        | item | units | price  | shipping |
      | Mercado Livre · Loja X (123) | SSD  | 1     | 100.00 | 10.00    |
      | Mercado Livre · Loja X (456) | SSD  | 1     | 101.00 | 10.00    |

  Scenario: Stock and limit per customer
    Given products "SSD"
    When the sources are collected on 2026-12-20 09:00 and show
      | source   | shows | card   | stock | limit |
      | Kabum    | SSD   | 100.00 | 5     | 2     |
      | Pichau   | SSD   | 110.00 | 1     |       |
      | Terabyte | SSD   | 120.00 |       |       |
    And a plan is made on 2026-12-20 10:00 for 5 "SSD"
    Then the plan buys
      | order    | item | units | price  | shipping |
      | Kabum    | SSD  | 2     | 100.00 | 0.00     |
      | Pichau   | SSD  | 1     | 110.00 | 0.00     |
      | Terabyte | SSD  | 2     | 120.00 | 0.00     |

  Scenario: Recent offers of a failing source
    Given products "SSD"
    When the sources are collected on 2026-12-20 09:00 and show
      | source | shows | card   |
      | Kabum  | SSD   | 110.00 |
      | Pichau | SSD   | 100.00 |
    And no page of Pichau can be read on 2026-12-20 09:30
    And a plan is made on 2026-12-20 10:00 for 1 "SSD"
    Then the plan buys
      | order | item | units | price  | shipping |
      | Kabum | SSD  | 1     | 110.00 | 0.00     |
    And the plan uses no stale data, as of 2026-12-20 09:00
    When a plan that includes stale offers is made on 2026-12-20 10:00 for 1 "SSD"
    Then the plan buys
      | order  | item | units | price  | shipping |
      | Pichau | SSD  | 1     | 100.00 | 0.00     |
    And the plan is flagged as using stale data, as of 2026-12-20 09:00

  Scenario: Only open listings linked to a planned product give offers
    Given products "SSD, SSD 2TB"
    When the sources are collected on 2026-12-20 08:00 and show
      | source   | shows   | card   |
      | Pichau   | SSD     | 100.00 |
      | Kabum    | SSD     | 200.00 |
      | Terabyte | SSD 2TB | 90.00  |
    And the sources are collected on 2026-12-20 09:00 and show
      | source        | seller | shows   | card  |
      | Mercado Livre | Loja A | unknown | 80.00 |
    And the page of Pichau is gone on 2026-12-20 09:30
    And a plan that includes stale offers is made on 2026-12-20 10:00 for 1 "SSD"
    Then the plan buys
      | order | item | units | price  | shipping |
      | Kabum | SSD  | 1     | 200.00 | 0.00     |
    When the sources are collected on 2026-12-20 11:00 and show
      | source | shows | card   |
      | Pichau | SSD   | 105.00 |
    And a plan is made on 2026-12-20 12:00 for 1 "SSD"
    Then the plan buys
      | order  | item | units | price  | shipping |
      | Pichau | SSD  | 1     | 105.00 | 0.00     |

  Scenario: A source without a shipping rate
    Given products "SSD, Fan"
    And Pichau has no shipping rate
    When the sources are collected on 2026-12-20 09:00 and show
      | source | shows | card   |
      | Kabum  | SSD   | 100.00 |
      | Pichau | SSD   | 110.00 |
    And a plan is asked for on 2026-12-20 10:00 for 1 "SSD"
    Then the plan is refused because "Pichau" has no shipping fee, and nothing is saved
    When a plan is made on 2026-12-20 10:00 for 1 "Fan"
    Then the plan buys nothing and "Fan" is unfulfillable because of "no_offers"

  Scenario: A deadline
    Given products "SSD"
    When the sources are collected on 2026-12-20 09:00 and show
      | source | shows | card   |
      | Kabum  | SSD   | 100.00 |
    And a plan with the deadline 2027-01-15 is made on 2026-12-20 10:00 for 1 "SSD"
    Then the plan buys nothing and "SSD" is unfulfillable because of "only_undated_offers"
