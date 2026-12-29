-- SQLite only. Use a consistent private offline copy, opened read-only.
-- Bind :entity_id as text. No result is not a count of zero.
-- Counts are not evidence of ownership, anonymity or complete erasure.
WITH abc_events AS (
    SELECT CASE WHEN json_valid(d.shared_data) THEN
        CASE WHEN json_type(d.shared_data, '$.entity_id') = 'text'
             THEN json_extract(d.shared_data, '$.entity_id') END
    END AS anchor
    FROM events AS e
    JOIN event_types AS t ON t.event_type_id = e.event_type_id
    LEFT JOIN event_data AS d ON d.data_id = e.data_id
    WHERE t.event_type GLOB 'abc_emergency_*'
), event_counts AS (
    SELECT count(*) FILTER (WHERE anchor = :entity_id) AS linked_abc_events,
           count(*) FILTER (WHERE anchor IS NULL OR anchor NOT GLOB '?*.?*'
                            OR anchor GLOB '*[^a-z0-9_.]*' OR anchor GLOB '*.*.*')
               AS unresolved_abc_events_all_entries
    FROM abc_events
)
SELECT (SELECT count(*) FROM states AS s
        JOIN states_meta AS m ON m.metadata_id = s.metadata_id
        WHERE m.entity_id = :entity_id) AS state_rows,
       (SELECT count(*) FROM statistics_short_term AS s
        JOIN statistics_meta AS m ON m.id = s.metadata_id
        WHERE m.statistic_id = :entity_id) AS short_term_rows,
       (SELECT count(*) FROM statistics AS s
        JOIN statistics_meta AS m ON m.id = s.metadata_id
        WHERE m.statistic_id = :entity_id) AS long_term_rows,
       linked_abc_events, unresolved_abc_events_all_entries,
       (SELECT count(*) FROM events AS e
        JOIN event_types AS t ON t.event_type_id = e.event_type_id
        JOIN event_data AS d ON d.data_id = e.data_id
        WHERE t.event_type = 'entity_registry_updated'
          AND CASE WHEN json_valid(d.shared_data) THEN
              json_extract(d.shared_data, '$.entity_id') = :entity_id OR
              json_extract(d.shared_data, '$.old_entity_id') = :entity_id
          END) AS linked_registry_events
FROM event_counts
WHERE typeof(:entity_id) = 'text' AND :entity_id GLOB '?*.?*'
  AND :entity_id NOT GLOB '*[^a-z0-9_.]*' AND :entity_id NOT GLOB '*.*.*';
