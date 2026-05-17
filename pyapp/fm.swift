// fm.swift — tiny FoundationModels CLI for BetterDict.
//
// Usage:  fm [--stream]   (always reads JSON from stdin)
//
// Stdin JSON shape:
//   {
//     "system":     "<instructions string>",
//     "user":       "<user prompt string>",
//     "max_tokens": 600           // optional, default 600
//   }
//
// Modes:
//   default  — waits for the full response, prints it once to stdout.
//   --stream — emits each cumulative snapshot as a single line of stdout
//              terminated by '\n'. Each line is the FULL response so far
//              (FoundationModels yields cumulative snapshots, not deltas).
//              Stdout is flushed after every snapshot so the consuming
//              process can read it incrementally.
//
// On failure exits non-zero and writes a single line to stderr like:
//   ERROR: <kind>: <message>
//
// Build:
//   swiftc -O fm.swift -o fm -framework FoundationModels
//
// Requires: macOS 26+, Apple Silicon, Apple Intelligence enabled.

import Foundation
#if canImport(FoundationModels)
import FoundationModels
#endif

struct Prompt: Decodable {
    let system: String
    let user: String
    let maxTokens: Int?

    enum CodingKeys: String, CodingKey {
        case system, user
        case maxTokens = "max_tokens"
    }
}

func die(_ kind: String, _ msg: String) -> Never {
    FileHandle.standardError.write(Data("ERROR: \(kind): \(msg)\n".utf8))
    exit(1)
}

func loadPromptFromStdin() -> Prompt {
    let data = FileHandle.standardInput.readDataToEndOfFile()
    do {
        return try JSONDecoder().decode(Prompt.self, from: data)
    } catch {
        die("input", "invalid JSON: \(error.localizedDescription)")
    }
}

func writeLine(_ s: String) {
    // Each snapshot becomes one '\n'-terminated line on stdout. We
    // escape any embedded newlines in the snapshot to keep the framing
    // simple for the Python consumer.
    let escaped = s
        .replacingOccurrences(of: "\\", with: "\\\\")
        .replacingOccurrences(of: "\n", with: "\\n")
    FileHandle.standardOutput.write(Data((escaped + "\n").utf8))
    // Force-flush so the consumer sees the line immediately.
    try? FileHandle.standardOutput.synchronize()
}

@available(macOS 26.0, *)
func runOnce(_ p: Prompt) async {
    let model = SystemLanguageModel.default
    switch model.availability {
    case .available:
        break
    case .unavailable(let reason):
        die("unavailable", "\(reason)")
    @unknown default:
        die("unavailable", "unknown availability state")
    }

    let session = LanguageModelSession(instructions: p.system)
    let options = GenerationOptions(maximumResponseTokens: p.maxTokens ?? 600)

    do {
        let response = try await session.respond(to: p.user, options: options)
        FileHandle.standardOutput.write(Data(response.content.utf8))
    } catch {
        die("generate", "\(error.localizedDescription)")
    }
}

@available(macOS 26.0, *)
func runStream(_ p: Prompt) async {
    let model = SystemLanguageModel.default
    switch model.availability {
    case .available:
        break
    case .unavailable(let reason):
        die("unavailable", "\(reason)")
    @unknown default:
        die("unavailable", "unknown availability state")
    }

    let session = LanguageModelSession(instructions: p.system)
    let options = GenerationOptions(maximumResponseTokens: p.maxTokens ?? 600)

    do {
        let stream = session.streamResponse(to: p.user, options: options)
        for try await snapshot in stream {
            // `snapshot.content` is the cumulative response so far.
            writeLine(snapshot.content)
        }
    } catch {
        die("generate", "\(error.localizedDescription)")
    }
}

if #available(macOS 26.0, *) {
    let args = CommandLine.arguments
    let stream = args.contains("--stream")
    let prompt = loadPromptFromStdin()
    let semaphore = DispatchSemaphore(value: 0)
    Task {
        if stream {
            await runStream(prompt)
        } else {
            await runOnce(prompt)
        }
        semaphore.signal()
    }
    semaphore.wait()
} else {
    die("os", "FoundationModels requires macOS 26 or later")
}
