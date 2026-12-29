variable "workspace_display_name" {
  type        = string
  default     = "contoso-fabric-contest"
  description = "Fabric ワークスペース名"
}

variable "capacity_name" {
  type        = string
  default     = null
  description = "既存キャパシティ名。試用版キャパシティを使う場合は null のままにし、workspace_id を使う運用に切り替える（README 参照）"
}

variable "workspace_id" {
  type        = string
  default     = null
  description = "試用版など Terraform でワークスペースを作成しない場合に、既存ワークスペースの ID を渡す"
}

variable "unit_price_jpy" {
  type        = number
  default     = 30
  description = "金額換算に使う電力単価（円/kWh、仮置きの前提値）"
}
