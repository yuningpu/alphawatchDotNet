using AlphaWatch.Services;
using Microsoft.Extensions.Options;
using System.Net.Http.Headers;

var builder = WebApplication.CreateBuilder(args);

// Add services to the container.
builder.Services.AddControllersWithViews();

var provider = builder.Configuration["AI:Provider"] ?? "Gemini";
builder.Services.Configure<AiProviderOptions>(
    builder.Configuration.GetSection($"AI:Providers:{provider}"));

builder.Services.AddHttpClient<IAiService, ChatCompletionsService>((sp, client) =>
{
    var o = sp.GetRequiredService<IOptions<AiProviderOptions>>().Value;
    client.BaseAddress = new Uri(o.BaseUrl);
    client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", o.ApiKey);
    client.Timeout = TimeSpan.FromSeconds(60);
});



var app = builder.Build();

// Configure the HTTP request pipeline.
if (!app.Environment.IsDevelopment())
{
    app.UseExceptionHandler("/Home/Error");
    // The default HSTS value is 30 days. You may want to change this for production scenarios, see https://aka.ms/aspnetcore-hsts.
    app.UseHsts();
}

app.UseHttpsRedirection();
app.UseRouting();

app.UseAuthorization();

app.MapStaticAssets();

app.MapControllerRoute(
    name: "default",
    pattern: "{controller=Home}/{action=Index}/{id?}")
    .WithStaticAssets();


app.Run();
