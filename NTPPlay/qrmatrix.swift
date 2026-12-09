// Print the QR code for a text as rows of 0/1 modules (1 = dark), using Core Image's
// generator (macOS only). mklogo.py runs it for --qr.
// Usage: swift qrmatrix.swift TEXT [L|M|Q|H]
import CoreImage
import Foundation

let args = CommandLine.arguments
guard args.count >= 2 else {
    FileHandle.standardError.write("usage: qrmatrix.swift TEXT [L|M|Q|H]\n".data(using: .utf8)!)
    exit(1)
}
let filter = CIFilter(name: "CIQRCodeGenerator")!
filter.setValue(args[1].data(using: .utf8), forKey: "inputMessage")
filter.setValue(args.count > 2 ? args[2] : "M", forKey: "inputCorrectionLevel")
let image = filter.outputImage!
let w = Int(image.extent.width), h = Int(image.extent.height)
var pixels = [UInt8](repeating: 0, count: w * h * 4)
CIContext().render(image, toBitmap: &pixels, rowBytes: w * 4, bounds: image.extent,
                   format: .RGBA8, colorSpace: CGColorSpaceCreateDeviceRGB())
for y in 0..<h {
    var row = ""
    for x in 0..<w { row += pixels[(y * w + x) * 4] < 128 ? "1" : "0" }
    print(row)
}
