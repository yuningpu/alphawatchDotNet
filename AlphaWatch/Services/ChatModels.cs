using System.Text.Json.Serialization;

namespace AlphaWatch.Services;

public record ChatMessage(string Role, string Content);

public record ChatTool(string Type);

public record ChatRequest(
    string Model,
    IReadOnlyList<ChatMessage> Messages,
    [property: JsonPropertyName("reasoning_effort")] string? ReasoningEffort = null,
    IReadOnlyList<ChatTool>? Tools = null);

public record ChatResponse(
    string Id,
    string Model,
    IReadOnlyList<ChatChoice> Choices,
    ChatUsage? Usage);

public record ChatChoice(
    int Index,
    ChatMessage Message,
    [property: JsonPropertyName("finish_reason")] string? FinishReason);

public record ChatUsage(
    [property: JsonPropertyName("prompt_tokens")] int PromptTokens,
    [property: JsonPropertyName("completion_tokens")] int CompletionTokens,
    [property: JsonPropertyName("total_tokens")] int TotalTokens);