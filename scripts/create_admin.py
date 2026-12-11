"""Create the initial administrator interactively; password is not in shell history."""
import argparse
import getpass
from dotenv import load_dotenv
load_dotenv()
from src.api.auth import accounts

def main():
    p=argparse.ArgumentParser(); p.add_argument('--email',required=True); a=p.parse_args()
    password=getpass.getpass('Admin password (12+ characters): ')
    if password!=getpass.getpass('Confirm password: '): raise SystemExit('Passwords do not match')
    row=accounts().create(a.email,'admin',password); print('Administrator created:',row['email'])
if __name__=='__main__': main()
