# ワークスペース（control plane）
# 試用版キャパシティでは capacity の割り当てが Terraform 経由でできない場合がある。
# その場合は var.workspace_id に既存ワークスペースを指定し、このリソースを無効化する。
data "fabric_capacity" "this" {
  count        = var.capacity_name != null ? 1 : 0
  display_name = var.capacity_name
}

resource "fabric_workspace" "this" {
  count        = var.workspace_id == null ? 1 : 0
  display_name = var.workspace_display_name
  capacity_id  = try(data.fabric_capacity.this[0].id, null)
}

locals {
  workspace_id = var.workspace_id != null ? var.workspace_id : fabric_workspace.this[0].id
}
