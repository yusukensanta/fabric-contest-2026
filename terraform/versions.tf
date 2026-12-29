terraform {
  required_version = ">= 1.8, < 2.0"

  required_providers {
    fabric = {
      source  = "microsoft/fabric"
      version = "~> 1.16"
    }
  }
}

provider "fabric" {
  # 認証は Azure CLI ログインまたは環境変数（FABRIC_* / ARM_*）に委ねる。
  # 認証情報をこのリポジトリに書かないこと。
}
