def book_link(conn, member_id, document_id):
    rows = conn.execute('''
        SELECT i.id, d.status
        FROM remarkable_documents d
        JOIN items i ON (
          (d.status IN ('taken', 'double') AND i.id = d.item_id)
          OR (d.status = 'known' AND d.item_id IS NULL AND CASE WHEN json_valid(i.extra) THEN
            json_extract(i.extra, '$.source') = 'remarkable' AND json_extract(i.extra, '$.remarkable_id') = d.id
          ELSE 0 END)
        )
        WHERE d.id = ? AND i.deleted_at IS NULL
          AND i.owner_id = ? AND EXISTS (
            SELECT 1 FROM users u WHERE u.id = i.owner_id AND u.status = 'active'
              AND (u.account_scope = 'library' OR EXISTS (
                SELECT 1 FROM product_access p WHERE p.user_id = u.id
                  AND p.product = 'library' AND p.status = 'granted'
              ))
          )
        LIMIT 2
    ''', (document_id, member_id)).fetchall()
    if len(rows) != 1:
        return None
    row = rows[0]
    return {'itemId': row[0], 'match': {'known': 'legacy', 'double': 'equivalent', 'taken': 'intake'}[row[1]]}
