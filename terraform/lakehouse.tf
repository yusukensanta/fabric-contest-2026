resource "fabric_lakehouse" "contoso" {
  workspace_id = local.workspace_id
  display_name = "contoso_lh"
}
