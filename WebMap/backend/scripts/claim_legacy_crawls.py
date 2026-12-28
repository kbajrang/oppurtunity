"""Assign pre-account crawls to an explicitly selected WebMap account."""
import argparse
import os
from backend.app.database.store import Store

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--email',required=True,help='Account that should own unassigned historical crawls')
parser.add_argument('--confirm-all-unassigned',action='store_true',help='Required acknowledgement before assigning all unowned crawls')
args=parser.parse_args()
if not args.confirm_all_unassigned:
    parser.error('Pass --confirm-all-unassigned after reviewing the target account and database backup.')
store=Store(os.environ.get('WEBMAP_DB_PATH'))
with store.connect() as db:
    user=db.execute('SELECT id,email FROM users WHERE email=?',(args.email.strip().lower(),)).fetchone()
    if not user:parser.error('The specified account does not exist.')
    count=db.execute('SELECT COUNT(*) FROM crawls WHERE owner_user_id IS NULL').fetchone()[0]
    db.execute('UPDATE crawls SET owner_user_id=? WHERE owner_user_id IS NULL',(user['id'],))
print(f"Assigned {count} historical crawls to {user['email']}. No crawl or extracted content was changed.")
