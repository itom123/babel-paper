def book_link(conn, member_id, document_id):
    row = conn.execute('''
        SELECT i.id, d.status
        FROM remarkable_documents d
        JOIN items i ON i.id = d.item_id
        WHERE d.id = ? AND d.status IN ('taken', 'double') AND i.deleted_at IS NULL
          AND i.owner_id = ? AND EXISTS (
            SELECT 1 FROM users u WHERE u.id = i.owner_id AND u.status = 'active'
              AND (u.account_scope = 'library' OR EXISTS (
                SELECT 1 FROM product_access p WHERE p.user_id = u.id
                  AND p.product = 'library' AND p.status = 'granted'
              ))
          )
    ''', (document_id, member_id)).fetchone()
    if row is None:
        return None
    return {'itemId': row[0], 'match': 'equivalent' if row[1] == 'double' else 'intake'}
