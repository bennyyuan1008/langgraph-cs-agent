"""
企业及用户注册 CLI

用法:
  # 快速创建企业 + 初始管理员
  python scripts/register_enterprise.py quick-setup \\
      --enterprise-id ent-acme --name "ACME Corp" \\
      --admin-username admin --admin-password admin123

  # 仅注册企业（不创建用户）
  python scripts/register_enterprise.py register-ent \\
      --enterprise-id ent-acme --name "ACME Corp" --admin-password admin123

  # 向已有企业添加用户
  python scripts/register_enterprise.py add-user \\
      --enterprise-id ent-acme --username zhangsan --password pass123 --display-name "张三"
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from auth.enterprise_store import EnterpriseStore
from auth.user_store import UserStore


def cmd_register_ent(args: argparse.Namespace):
    """注册新企业"""
    store = EnterpriseStore(db_path=args.db_path)
    try:
        result = store.register(args.enterprise_id, args.name, args.admin_password)
        print(f"✅ 企业注册成功：{result['enterprise_id']} ({result['name']})")
    except ValueError as e:
        print(f"❌ {e}")
        sys.exit(1)


def cmd_add_user(args: argparse.Namespace):
    """向企业添加用户"""
    store = UserStore(db_path=args.db_path)
    try:
        result = store.register_user(
            enterprise_id=args.enterprise_id,
            username=args.username,
            password=args.password,
            display_name=args.display_name or args.username,
            role=args.role,
        )
        print(f"✅ 用户创建成功：{result['username']} ({result['display_name']}) @ {result['enterprise_id']}")
        print(f"   用户 ID: {result['user_id']}")
    except ValueError as e:
        print(f"❌ {e}")
        sys.exit(1)


def cmd_quick_setup(args: argparse.Namespace):
    """一步创建企业 + 初始管理员"""
    # 注册企业
    ent_store = EnterpriseStore(db_path=args.db_path)
    try:
        ent_store.register(args.enterprise_id, args.name, args.admin_password)
        print(f"✅ 企业注册成功：{args.enterprise_id} ({args.name})")
    except ValueError as e:
        print(f"❌ 企业注册失败: {e}")
        sys.exit(1)

    # 创建管理员用户
    user_store = UserStore(db_path=args.db_path)
    try:
        result = user_store.register_user(
            enterprise_id=args.enterprise_id,
            username=args.admin_username,
            password=args.admin_password,
            display_name="管理员",
            role="admin",
        )
        print(f"✅ 管理员创建成功：{result['username']} ({result['display_name']})")
        print(f"   用户 ID: {result['user_id']}")
    except ValueError as e:
        print(f"❌ 管理员创建失败: {e}")
        sys.exit(1)

    print(f"\n🎉 快速初始化完成！登录信息：")
    print(f"   企业 ID: {args.enterprise_id}")
    print(f"   用户名:  {args.admin_username}")
    print(f"   密码:    {args.admin_password}")


def main():
    parser = argparse.ArgumentParser(description="企业及用户注册管理工具")
    parser.add_argument("--db-path", default=None, help="system.db 路径（默认 data/system.db）")

    sub = parser.add_subparsers(dest="command", required=True)

    # register-ent
    p_ent = sub.add_parser("register-ent", help="注册新企业")
    p_ent.add_argument("--enterprise-id", required=True, help="企业唯一标识")
    p_ent.add_argument("--name", required=True, help="企业名称")
    p_ent.add_argument("--admin-password", required=True, help="管理员密码")
    p_ent.set_defaults(func=cmd_register_ent)

    # add-user
    p_user = sub.add_parser("add-user", help="给企业添加用户")
    p_user.add_argument("--enterprise-id", required=True, help="企业唯一标识")
    p_user.add_argument("--username", required=True, help="用户名")
    p_user.add_argument("--password", required=True, help="密码")
    p_user.add_argument("--display-name", help="显示名（默认用用户名）")
    p_user.add_argument("--role", default="member", choices=["admin", "member"], help="角色（默认 member）")
    p_user.set_defaults(func=cmd_add_user)

    # quick-setup
    p_qs = sub.add_parser("quick-setup", help="一步创建企业 + 初始管理员")
    p_qs.add_argument("--enterprise-id", required=True)
    p_qs.add_argument("--name", required=True)
    p_qs.add_argument("--admin-username", required=True)
    p_qs.add_argument("--admin-password", required=True)
    p_qs.set_defaults(func=cmd_quick_setup)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
