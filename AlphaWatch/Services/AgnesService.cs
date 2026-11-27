using Microsoft.Extensions.Options;
using System.Text.Json;
using static System.Net.WebRequestMethods;

namespace AlphaWatch.Services
{
    public class AgnesService (HttpClient http, IOptions<AgnesOptions> options, ILogger<AgnesService> logger) : IAiService
    {
        private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web);
        private readonly AgnesOptions _opts = options.Value;

        public async Task<string> AskAsync(string prompt, CancellationToken ct = default)
        {
            var resp = await ChatAsync([new ChatMessage("user", prompt)], ct);
            return resp.Choices.FirstOrDefault()?.Message.Content ?? "";
        }

        public async Task<ChatResponse> ChatAsync(IReadOnlyList<ChatMessage> messages, CancellationToken ct = default)
        {
            var request = new ChatRequest(_opts.Model, messages);

            using var httpResp = await http.PostAsJsonAsync("v1/chat/completions", request, Json, ct);

            if (!httpResp.IsSuccessStatusCode)
            {
                var body = await httpResp.Content.ReadAsStringAsync(ct);
                logger.LogError("Agnes API {Status}: {Body}", (int)httpResp.StatusCode, body);
                throw new HttpRequestException($"Agnes API error {(int)httpResp.StatusCode}", null, httpResp.StatusCode);
            }

            return await httpResp.Content.ReadFromJsonAsync<ChatResponse>(Json, ct)
                   ?? throw new InvalidOperationException("Empty response from Agnes API");
        }
    }
}
