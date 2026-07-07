/**
 * 抖音评论自动回复脚本
 *
 * 用法:
 *   node reply_comment.js <VIDEO_ID> <COMMENT_ID> <REPLY_TEXT>
 *
 * 示例:
 *   node reply_comment.js 7653705106181466614 7654019578859127590 "感谢你的评论！"
 *
 * 依赖: npm install playwright
 *
 * 注意: 需要先登录抖音账号（脚本使用持久化浏览器 profile 保存登录态）
 */

const { chromium } = require('playwright');
const path = require('path');
const os = require('os');

// ─── 配置 ────────────────────────────────────────────────────────────────────

const CONFIG = {
  // 持久化 profile 目录（保存登录 cookie，避免每次重新登录）
  userDataDir: path.join(os.homedir(), '.douyin-playwright-profile'),
  // 等待超时（ms）
  timeout: 30000,
  // 评论滚动加载时的最大尝试次数
  maxScrollAttempts: 10,
};

// ─── 选择器常量（基于页面 DOM 分析） ──────────────────────────────────────────

const SELECTORS = {
  // 评论项容器
  commentItem: '[data-e2e="comment-item"]',
  // 评论 ID 锚点：id="tooltip_{COMMENT_ID}"
  commentIdAnchor: (commentId) => `#tooltip_${commentId}`,
  // 评论内展开回复按钮（"展开N条回复"）
  expandReplies: '.comment-reply-expand-btn',
  // 回复按钮（每条评论右下角的"回复"）
  replyBtn: '.LpRGQ4Gi',
  // 评论富文本输入框（Draft.js contenteditable）
  editor: '.public-DraftEditor-content',
  // 输入框获得焦点时的占位符（验证回复目标是否正确）
  editorPlaceholder: '[id^="placeholder-"]',
  // 发送按钮（红色圆形 ↑ 箭头，页面存在两个 .f5hSYimo，可见态带 .siaMKBB_ 类）
  sendBtn: '.f5hSYimo.siaMKBB_',
  // 评论区主容器（用于判断评论已加载）
  commentMain: '.comment-mainContent',
};

// ─── 核心函数 ────────────────────────────────────────────────────────────────

/**
 * 在评论列表中查找指定 ID 的评论元素。
 * 如果当前屏幕内不可见，则向下滚动评论区并等待懒加载。
 *
 * @param {import('playwright').Page} page
 * @param {string} commentId
 * @returns {Promise<import('playwright').ElementHandle|null>}
 */
async function findCommentById(page, commentId) {
  const anchorSelector = SELECTORS.commentIdAnchor(commentId);

  for (let attempt = 0; attempt < CONFIG.maxScrollAttempts; attempt++) {
    // 1. 检查评论是否已在 DOM 中
    const anchor = await page.$(anchorSelector);
    if (anchor) {
      // 找到对应的评论项容器（向上找 [data-e2e="comment-item"]）
      const commentItem = await anchor.evaluateHandle((el) => {
        let current = el;
        while (current && current !== document.body) {
          if (current.getAttribute('data-e2e') === 'comment-item') return current;
          current = current.parentElement;
        }
        return null;
      });

      if (commentItem && (await commentItem.asElement())) {
        console.log(`✅ 找到评论 ID: ${commentId}`);
        return commentItem.asElement();
      }
    }

    // 2. 未找到 → 滚动评论容器加载更多
    console.log(`⏳ 第 ${attempt + 1} 次滚动加载评论...`);
    await page.evaluate(() => {
      const commentList = document.querySelector('.comment-mainContent');
      if (commentList) {
        commentList.scrollTop += 800;
      } else {
        window.scrollBy(0, 800);
      }
    });
    await page.waitForTimeout(1500);
  }

  console.error(`❌ 未找到评论 ID: ${commentId}（已滚动 ${CONFIG.maxScrollAttempts} 次）`);
  return null;
}

/**
 * 对指定评论发起回复。
 *
 * @param {import('playwright').Page} page
 * @param {import('playwright').ElementHandle} commentItem - 评论项 DOM 元素
 * @param {string} replyText - 回复内容
 */
async function replyToComment(page, commentItem, replyText) {
  // 1. 将评论滚动到可视区域
  await commentItem.scrollIntoViewIfNeeded();
  await page.waitForTimeout(500);

  // 2. 点击"回复"按钮
  const replyBtn = await commentItem.$(SELECTORS.replyBtn);
  if (!replyBtn) throw new Error('未找到"回复"按钮，请检查评论项结构');
  await replyBtn.click();
  console.log('✅ 已点击"回复"按钮');

  // 3. 等待编辑器获得焦点（占位符变为"回复@xxx"）
  await page.waitForFunction(() => {
    const placeholder = document.querySelector('[id^="placeholder-"]');
    return placeholder && placeholder.textContent.includes('回复@');
  }, { timeout: CONFIG.timeout });

  const placeholder = await page.$eval(
    SELECTORS.editorPlaceholder,
    (el) => el.textContent.trim()
  );
  console.log(`✅ 回复目标确认: "${placeholder}"`);

  // 4. 输入回复内容（使用 Playwright keyboard 模拟真实按键）
  const editor = await page.$(SELECTORS.editor);
  if (!editor) throw new Error('未找到评论输入框');
  await editor.click();
  // Draft.js 依赖键盘事件触发 onChange，必须用 keyboard.type 而非 fill()
  await page.keyboard.type(replyText, { delay: 50 });
  console.log(`✅ 已输入回复内容: "${replyText}"`);

  // 5. 等待发送按钮可见（输入内容后才出现；用 visibility 避免命中隐藏态）
  await page.waitForSelector(SELECTORS.sendBtn, { state: 'visible', timeout: CONFIG.timeout });

  // 6. 点击可见的发送按钮
  await page.click(SELECTORS.sendBtn);
  console.log('✅ 已点击发送按钮');

  // 7. 等待评论输入框清空（表示发送成功）
  await page.waitForFunction(() => {
    const editor = document.querySelector('.public-DraftEditor-content');
    return editor && editor.textContent.trim() === '';
  }, { timeout: CONFIG.timeout });

  console.log('🎉 回复发送成功！');
}

// ─── 主流程 ──────────────────────────────────────────────────────────────────

async function main() {
  const [, , videoId, commentId, replyText] = process.argv;

  if (!videoId || !commentId || !replyText) {
    console.error('用法: node reply_comment.js <VIDEO_ID> <COMMENT_ID> <REPLY_TEXT>');
    console.error('示例: node reply_comment.js 7653705106181466614 7654019578859127590 "感谢评论！"');
    process.exit(1);
  }

  const videoUrl = `https://www.douyin.com/video/${videoId}`;
  console.log(`\n📹 视频: ${videoUrl}`);
  console.log(`💬 目标评论 ID: ${commentId}`);
  console.log(`✍️  回复内容: ${replyText}\n`);

  const browser = await chromium.launchPersistentContext(CONFIG.userDataDir, {
    headless: false, // 设为 true 可后台运行（需已登录）
    viewport: { width: 1440, height: 900 },
    args: ['--no-sandbox'],
  });

  const page = await browser.newPage();

  try {
    // 1. 导航到视频页
    console.log('🌐 正在导航到视频页...');
    await page.goto(videoUrl, { waitUntil: 'domcontentloaded', timeout: CONFIG.timeout });

    // 2. 等待评论区加载
    console.log('⏳ 等待评论区加载...');
    await page.waitForSelector(SELECTORS.commentMain, { timeout: CONFIG.timeout });
    await page.waitForSelector(SELECTORS.commentItem, { timeout: CONFIG.timeout });
    console.log('✅ 评论区已加载');

    // 3. 查找目标评论
    const commentItem = await findCommentById(page, commentId);
    if (!commentItem) {
      throw new Error(`找不到评论 ID: ${commentId}`);
    }

    // 4. 执行回复
    await replyToComment(page, commentItem, replyText);

  } catch (err) {
    console.error('❌ 出错:', err.message);
    // 截图保存错误现场
    await page.screenshot({ path: 'error-screenshot.png' });
    console.log('📸 错误截图已保存: error-screenshot.png');
  } finally {
    await browser.close();
  }
}

main();
