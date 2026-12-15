// Thành phần thu gọn/mở rộng theo chuẩn shadcn/ui dựa trên Radix Collapsible
import { cn } from 'cn'
import { Collapsible as CollapsiblePrimitive } from 'radix-ui'

// Khối gốc quản lý trạng thái mở/đóng
function Collapsible({ ...props }) {
  return <CollapsiblePrimitive.Root data-slot="collapsible" {...props} />
}

// Nút kích hoạt mở/đóng khối nội dung
function CollapsibleTrigger({ ...props }) {
  return <CollapsiblePrimitive.Trigger data-slot="collapsible-trigger" {...props} />
}

// Vùng nội dung trượt mượt khi mở/đóng
function CollapsibleContent({ className, ...props }) {
  return (
    <CollapsiblePrimitive.Content
      data-slot="collapsible-content"
      className={cn('collapsible-content', className)}
      {...props}
    />
  )
}

export { Collapsible, CollapsibleTrigger, CollapsibleContent }
