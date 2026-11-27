using System.Net.Http.Json;
using System.Text.Json;
using Microsoft.Extensions.Options;

namespace AlphaWatch.Services;

public class ChatCompletionsService(
    HttpClient http,
    IOptions<AiProviderOptions> options,
    ILogger<ChatCompletionsService> logger) : IAiService
{
    //private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web);
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web)
    {
        DefaultIgnoreCondition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull
    };
    private readonly AiProviderOptions _opts = options.Value;

    public async Task<string> AskAsync(string prompt, CancellationToken ct = default)
    {
        var resp = await ChatAsync([new ChatMessage("user", prompt)], ct);
        return resp.Choices.FirstOrDefault()?.Message.Content ?? "";
    }

    public async Task<ChatResponse> ChatAsync(IReadOnlyList<ChatMessage> messages, CancellationToken ct = default)
    {
        var tools = _opts.WebSearch ? new[] { new ChatTool("openrouter:web_search") } : null;
        var request = new ChatRequest(_opts.Model, messages, _opts.ReasoningEffort, tools);

        using var httpResp = await http.PostAsJsonAsync(_opts.ChatPath, request, Json, ct);

        if (!httpResp.IsSuccessStatusCode)
        {
            var body = await httpResp.Content.ReadAsStringAsync(ct);
            logger.LogError("AI API {Status}: {Body}", (int)httpResp.StatusCode, body);
            throw new HttpRequestException($"AI API error {(int)httpResp.StatusCode}", null, httpResp.StatusCode);
        }

        return await httpResp.Content.ReadFromJsonAsync<ChatResponse>(Json, ct)
               ?? throw new InvalidOperationException("Empty response from AI API");
    }
}